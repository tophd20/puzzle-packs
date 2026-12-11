# Puzzle Packs

Remote content repository for the Android puzzle app. Puzzle packs and images are hosted here and delivered via the **jsDelivr CDN** so new content can be pushed to players without releasing a Google Play app update.

---

## Live CDN Endpoints

* **Manifest URL:**
  `https://cdn.jsdelivr.net/gh/tophd20/puzzle-packs@main/manifest.json`
* **Pack JSON Pattern:**
  `https://cdn.jsdelivr.net/gh/tophd20/puzzle-packs@main/packs/<pack_id>/<pack_id>.json`
* **Image Asset Pattern:**
  `https://cdn.jsdelivr.net/gh/tophd20/puzzle-packs@main/packs/<pack_id>/images/<filename>.webp`

---

## Repository Structure

```text
puzzle-packs/
├── README.md
├── manifest.json
└── packs/
    └── pack_001/
        ├── pack_001.json
        └── images/
            ├── cover.webp
            ├── 01.webp
            └── ...
```

---

## `manifest.json` Format

The Android app checks `manifest.json` first to discover new packs or updated pack versions:

```json
{
  "schemaVersion": 1,
  "packs": [
    {
      "id": "pack_001",
      "title": "Starter Pack",
      "version": 1,
      "url": "https://jsdelivr.net"
    }
  ]
}
```

---

## How to Publish a New Puzzle Pack

1. **Create a new pack folder** under `packs/` (e.g., `packs/pack_002/`).
2. **Add images** inside `packs/pack_002/images/` (use optimized `.webp` files for fast mobile downloads).
3. **Create `pack_002.json`** inside `packs/pack_002/` referencing the jsDelivr URLs for its cover and puzzle images.
4. **Register the pack in `manifest.json`** by adding a new object to the `"packs"` array (or increment `"version"` if updating an existing pack).
5. **Commit and push** changes to `main`:
   ```powershell
   git add .
   git commit -m "Add pack_002"
   git push
   ```