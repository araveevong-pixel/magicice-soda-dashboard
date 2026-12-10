# Magic Ice Soda — KOL Dashboard

Live: https://araveevong-pixel.github.io/magicice-soda-dashboard/

- KOL list, post links, KPI (800,000 views total, 160,000 per KOL) and media (20,000; 4,000 per KOL) live in `config.json`.
- GitHub Actions scrapes every TikTok clip about every 30 minutes and writes `data/live.json` + `data/history.json` only.
- To add or change a clip, edit `post_url` for that KOL in `config.json`.
