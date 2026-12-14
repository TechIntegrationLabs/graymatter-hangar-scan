# Hosting the simulation link

## Live now (Sun 2026-12-13, approved by Will)

- **Public link:** https://hangar-scan-eight.vercel.app (Vercel project `hangar-scan`, team `til-abs`).
  It serves the built viewer, the finished runs bundled under `featured/`, and the design
  rationale page.
- **Scan backend:** the FastAPI app on the workstation (port 8011), reached through a Cloudflare
  quick tunnel. `/upload` and `/api/*` on the Vercel link redirect to it, and `/runs/*` is proxied
  so replay files load on the Vercel address.
- **Watchdog:** `python -m tools.hosting.keepalive` runs as the Windows scheduled task
  `HangarScanKeepalive` (at logon and every 10 minutes; a named mutex keeps it to one instance).
  Every minute it checks the API and the public address. If the API stops answering it starts it
  again. If the tunnel address stops answering it starts a new tunnel, rebuilds the static site
  with the new address and redeploys it, so the public link keeps working without anyone at the
  keyboard. It also asks Windows not to sleep. Log: `out/keepalive.log`. State:
  `out/keepalive_state.json` (current address and the list of bundled runs).
- **Change what is bundled, or publish a new viewer build:**
  `cd web && npm run build && cd ..`, then
  `python -m tools.hosting.keepalive --deploy --featured run_a,run_b --runs-dir <runs dir>`.
- **Remove after judging:** `schtasks /delete /tn HangarScanKeepalive /f`.
- **Limits to know about:**
  - The workstation must stay on and logged in for the 120 hours of judging. A reboot (for
    example a Windows update) stops the backend until someone logs in again; the bundled runs on
    the Vercel link keep working either way.
  - One job at a time on four cores from 2014. A small part takes a few minutes. The 787 took
    between 3.4 and 5.6 hours of wall clock in our own runs, depending on what else the machine
    was doing. The upload page says so.
  - Multi-GB downloads go over the home uplink.
  - A fixed backend address needs either Tailscale Funnel
    (one click by Will: https://login.tailscale.com/f/funnel?node=nYKLTb1d5m11CNTRL) or a small
    cloud VM (option B below). The watchdog makes the changing address workable, not elegant.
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

A 3 mm scan of an aircraft is a very large point cloud. That is a property of the 3 mm
coverage rule, not of this implementation: the 787 run `b787_final` exports 177 million points at a
minimum spacing of 2.6 mm. The hosted link therefore offers two quality settings and says so on the page:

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
- The image is built and exercised on Linux by the GitHub Actions workflow
  `.github/workflows/linux.yml` on every push: build, one scan in the container, the result check,
  and a start of the upload service. It has not been built on the development workstation
  (Docker Desktop was not running, and C: is nearly full).
