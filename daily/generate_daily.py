import argparse
import base64
import datetime
import io
import json
import os
from pathlib import Path
import random
import boto3
from PIL import Image, ImageFilter
import requests

# 1. Load environment variables
ACCOUNT_ID = os.environ["CF_ACCOUNT_ID"]
AI_TOKEN = os.environ["CF_AI_TOKEN"]
R2_ACCESS_KEY = os.environ["R2_ACCESS_KEY_ID"]
R2_SECRET_KEY = os.environ["R2_SECRET_ACCESS_KEY"]
BUCKET_NAME = os.environ["R2_BUCKET_NAME"]

COMPOSITION_RULE = (
    "Full-bleed, edge-to-edge composition extending completely to all four"
    " edges of the frame with zero white borders, margins, frames, or"
    " letterboxing. Rich textures and distinct visual landmarks throughout;"
    " avoid flat, uniform solid-color blocks—any open or uncluttered areas"
    " must feature noticeable tonal gradients, lighting falloff, or subtle"
    " surface variation."
)

HEADERS = {"Authorization": f"Bearer {AI_TOKEN}"}
BASE_DIR = Path("daily")


def resolve_next_missing_date(today: datetime.date, max_years_ahead: int = 5) -> datetime.date:
    """
    Start at today (Asia/Manila) and check only the current year's manifest.
    If every remaining day up to Dec 31 is already generated, check the next
    year's manifest and repeat until a missing day is found.
    """
    candidate = today
    start_year = candidate.year
    manifest_dir = BASE_DIR / "manifest"

    while candidate.year <= start_year + max_years_ahead:
        current_year = candidate.year
        manifest_file = manifest_dir / f"{current_year}.json"

        if not manifest_file.exists():
            return candidate

        with open(manifest_file, "r", encoding="utf-8") as f:
            manifest_data = json.load(f)

        # Walk day by day within current_year only
        while candidate.year == current_year:
            if candidate.strftime("%Y-%m-%d") not in manifest_data:
                return candidate
            candidate += datetime.timedelta(days=1)

        # Reached Jan 1 of (current_year + 1) because Dec 31 was already generated;
        # loop repeats with (current_year + 1).json

    raise RuntimeError(
        f"No missing dates found within {max_years_ahead} years starting from {start_year}."
    )


def parse_target_dates(date_arg: str | None) -> list[datetime.date]:
    ph_tz = datetime.timezone(datetime.timedelta(hours=8))
    if not date_arg or not date_arg.strip():
        today = datetime.datetime.now(ph_tz).date()
        next_missing = resolve_next_missing_date(today)
        print(f"[Auto] Resolved next missing date: {next_missing.isoformat()}")
        return [next_missing]

    raw = date_arg.strip()
    if ".." in raw:
        start_str, end_str = raw.split("..", 1)
        start_dt = datetime.date.fromisoformat(start_str.strip())
        end_dt = datetime.date.fromisoformat(end_str.strip())
        if end_dt < start_dt:
            raise ValueError("End date must be on or after start date.")
        days = (end_dt - start_dt).days + 1
        return [start_dt + datetime.timedelta(days=i) for i in range(days)]

    return [datetime.date.fromisoformat(raw)]


def generate_title(prompt_text: str, scene: str,style: str, existing_titles: list[str]) -> str:
    llm_url = f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT_ID}/ai/run/@cf/meta/llama-3.1-8b-instruct"
    avoid_clause = ""
    if existing_titles:
        recent = ", ".join(existing_titles[-25:])
        avoid_clause = f"\nAvoid reusing these recent titles: {recent}"

    llm_payload = {
        "messages": [
            {
                "role": "system",
                "content": (
                    "You name artwork for a cozy craft-atelier jigsaw puzzle app. "
                    "Return ONLY a short, poetic 1-to-4-word title in Title Case. "
                    "No quotes, no punctuation, no explanation."
                ),
            },
            {
                "role": "user",
                "content": f"Details: {prompt_text}\nArt Style: {style}{avoid_clause}",
            },
        ],
        "max_tokens": 20,
        "temperature": 0.75,
    }
    try:
        r = requests.post(llm_url, headers=HEADERS, json=llm_payload, timeout=30)
        r.raise_for_status()
        raw_title = r.json()["result"]["response"].strip().strip('"\'.')
        return raw_title if raw_title else scene
    except Exception as e:
        print(f"Title generation fallback triggered: {e}")
        return scene


def generate_for_date(target_date: datetime.date, s3_client, styles_list: list[dict], force: bool = False):
    date_str = target_date.strftime("%Y-%m-%d")
    year_str = target_date.strftime("%Y")

    scene_file = BASE_DIR / "scene" / f"{target_date.month:02d}.json"
    manifest_dir = BASE_DIR / "manifest"
    manifest_file = manifest_dir / f"{year_str}.json"
    day_index = target_date.day - 1  # Day 1 -> index 0

    manifest_dir.mkdir(parents=True, exist_ok=True)
    if manifest_file.exists():
        with open(manifest_file, "r", encoding="utf-8") as f:
            manifest_data = json.load(f)
    else:
        manifest_data = {}

    if date_str in manifest_data and not force:
        print(f"[{date_str}] Already exists in {manifest_file}. Skipping (pass --force to overwrite).")
        return

    with open(scene_file, "r", encoding="utf-8") as f:
        month_data = json.load(f)

    day_entry = month_data[day_index]
    scene_name = day_entry.get("scene") or day_entry.get("theme", "Daily Puzzle")
    scene_prompt = random.choice(day_entry["prompts"])

    chosen_style = random.choice(styles_list)
    style_name = chosen_style.get("name", "Custom Style")
    style_suffix = chosen_style["suffix"]

    final_prompt = f"{style_suffix.rstrip('.')}. Scene: {scene_prompt.rstrip('.')}. {COMPOSITION_RULE}"

    existing_titles = [entry.get("title", "") for entry in manifest_data.values() if entry.get("title")]
    puzzle_title = generate_title(scene_prompt, scene_name, style_name, existing_titles)

    print(f"[{date_str}] Title: {puzzle_title} | Scene: {scene_name} | Style: {style_name}")

    # Generate native 1920x1080 image via Cloudflare Workers AI (FLUX.2 Klein 4B)
    ai_url = f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT_ID}/ai/run/@cf/black-forest-labs/flux-2-klein-4b"
    form_data = {
        "prompt": (None, final_prompt),
        "width": (None, "1920"),
        "height": (None, "1080"),
    }

    res = requests.post(ai_url, headers=HEADERS, files=form_data, timeout=90)
    if not res.ok:
        print("Cloudflare error response:", res.text)
    res.raise_for_status()

    image_b64 = res.json()["result"]["image"]
    img_bytes = base64.b64decode(image_b64)

    # Encode directly to WebP (already 1920x1080!)
    img_1080p = Image.open(io.BytesIO(img_bytes)).convert("RGB")
    if img_1080p.size != (1920, 1080):
        img_1080p = img_1080p.resize((1920, 1080), Image.Resampling.LANCZOS)
        img_1080p = img_1080p.filter(
            ImageFilter.UnsharpMask(radius=1.0, percent=75, threshold=3)
        )

    webp_buffer = io.BytesIO()
    img_1080p.save(webp_buffer, format="WEBP", quality=88, method=6)
    webp_buffer.seek(0)

    # Upload image to R2 under daily/YYYY-MM-DD.webp
    object_key = f"daily/{date_str}.webp"
    s3_client.put_object(
        Bucket=BUCKET_NAME,
        Key=object_key,
        Body=webp_buffer,
        ContentType="image/webp",
        CacheControl="public, max-age=31536000, immutable",
    )
    print(f"[{date_str}] Uploaded -> https://cdn-tessera-atelier.workers.dev/{object_key}")

    # Update yearly manifest sorted chronologically by date
    manifest_data[date_str] = {
        "title": puzzle_title,
        "scene": scene_name,
        "artStyle": style_name,
    }
    sorted_manifest = dict(sorted(manifest_data.items()))

    with open(manifest_file, "w", encoding="utf-8") as f:
        json.dump(sorted_manifest, f, indent=2, ensure_ascii=False)

    print(f"[{date_str}] Saved to {manifest_file}")


def main():
    parser = argparse.ArgumentParser(description="Generate daily puzzle image(s).")
    parser.add_argument(
        "--date",
        type=str,
        default=None,
        help="Target date (YYYY-MM-DD) or range (YYYY-MM-DD..YYYY-MM-DD). Defaults to today in Asia/Manila.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Regenerate and overwrite even if the date already exists in the manifest.",
    )
    args = parser.parse_args()

    target_dates = parse_target_dates(args.date)
    style_file = BASE_DIR / "art_style.json"
    with open(style_file, "r", encoding="utf-8") as f:
        styles_list = json.load(f)

    s3 = boto3.client(
        service_name="s3",
        endpoint_url=f"https://{ACCOUNT_ID}.r2.cloudflarestorage.com",
        aws_access_key_id=R2_ACCESS_KEY,
        aws_secret_access_key=R2_SECRET_KEY,
        region_name="auto",
    )

    for dt in target_dates:
        generate_for_date(dt, s3, styles_list, force=args.force)


if __name__ == "__main__":
    main()