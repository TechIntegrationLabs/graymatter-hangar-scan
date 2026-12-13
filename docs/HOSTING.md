# Hosting the simulation link

## Live now (Sun 2026-12-13, approved by Will)

- **Public link:** https://hangar-scan-eight.vercel.app (Vercel project `hangar-scan`, team `til-abs`).
  It serves the built viewer with the sample replay and, once merged, the design rationale page.
- **Scan backend:** the FastAPI app on the workstation (port 8011), reached through a Cloudflare
  quick tunnel. `/upload` and `/api/*` on the Vercel link redirect to it, and `/runs/*` is proxied
  so replay files load on the Vercel address.
- **Rebuild and redeploy:**
  `python -m tools.hosting.build_site --backend <backend URL>` then, in `out/site`,
  `vercel deploy --prod --yes --scope til-abs`.
- **Limits to know about:**
  - A quick tunnel gets a new random address each time it restarts. After a restart, rebuild with
    the new address and redeploy (one minute). A fixed address needs either Tailscale Funnel
    (one click by Will: https://login.tailscale.com/f/funnel?node=nYKLTb1d5m11CNTRL) or a small
    cloud VM (option B below).
  - The workstation must stay on for the 120 hours of judging.
  - Multi-GB downloads go over the home uplink.
- **Code:** https://github.com/TechIntegrationLabs/graymatter-hangar-scan (private; judges need
  to be invited or the repository made public at submission).

## Background: what the service needs and the options considered

The submission needs a shareable link where judges upload an STL and download the PLY, live for
120 hours after submission.

## What the service needs

Measured on the workstation (4 cores from 2014, no usable GPU). Box: commit e4956a4. 787: run
`b787_f`, same commit, with other jobs sharing the CPU, so its wall clock is an upper bound:

| Object | Simulated mission | Wall clock | Output PLY | Scratch disk |
|---|---|---|---|---|
| Box 1.2 x 0.8 x 0.6 m | 11.7 min | 1.6 min | 5 MB (416,520 points) | under 1 GB |
| Boeing 787-10 sample | 55.0 min | 204 min | 2.58 GB (198,222,486 points) | 43 GB left on disk (19 GB of it the signed packet log; this run predates the clean-up of working files after export) |

- CPU: ray casting and filtering scale with cores. 4 modern vCPU is the floor, 8 is comfortable.
- RAM: 8 GB is enough for small and medium parts. The 787 run peaked at 41 GB across all Python
  processes on a machine that was also running other test jobs, so that figure is an upper bound,
  not a requirement. Plan on 32 GB for an aircraft at full quality until a clean run is measured.
- Disk: 20 GB free for small objects. An aircraft-size object at full 3 mm density wants 60 GB.
- One job at a time. The API already queues uploads (SQLite) and runs them in the background;
  the page shows progress, then the replay, the report and the download.

A 3 mm scan of an aircraft is hundreds of millions of points. That is a property of the 3 mm
coverage rule, not of this implementation: 2,100 m2 at one point per 2.2 mm is about 250 million
points. The hosted link therefore offers two quality settings and says so on the page:

- **Full (3 mm)**: the same pipeline the judges run locally. Default for objects under 200 m2.
- **Fast preview**: coarser sampling, minutes instead of an hour for an aircraft. Clearly labelled
  as a preview, with the reported coverage at 3 mm correspondingly lower.

## Options

| Option | Cost for the 5 days | Pros | Cons |
|---|---|---|---|
| A. This workstation behind a Cloudflare Tunnel | 0 | No new account, 96 GB RAM, big disk, already works | Must stay on for 120 h; home uplink for multi-GB downloads; slow CPU |
| B. Hetzner Cloud CCX33 (8 dedicated vCPU, 32 GB, 240 GB) | about EUR 0.10 per hour, about EUR 12 for 5 days | Fast, simple Docker host, fixed IP, cheap | New paid account; card needed |
| C. Fly.io or Render performance instance with a volume | about USD 25 to 60 for 5 days | Managed HTTPS, easy deploys | Volumes and memory cost more; cold-start and timeout limits to work around |
| D. Hugging Face Space (Docker, CPU upgrade) | free tier is 2 vCPU / 16 GB, upgrade about USD 0.03 to 0.40 per hour | No server to manage | Free tier too slow for big objects; ephemeral disk; code becomes public there |

**Recommendation: B, with A as the standby.** B gives judges a fast, always-on link for about the
price of a lunch, and A costs nothing to keep ready in case the VM has a problem during judging.

## Ready to go for a cloud VM

- `infra/Dockerfile` builds the viewer and the Python runtime in one image.
- `docker run -p 8000:8000 -v /data/runs:/runs --entrypoint python hangar-scan -m uvicorn api.app:app --host 0.0.0.0 --port 8000`
- `.dockerignore` keeps `private/`, local runs and the virtual environment out of the image.
- Not yet tested here: the Docker build itself (Docker Desktop was not running, and C: is nearly
  full).
