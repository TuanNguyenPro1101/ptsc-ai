This directory exists only so Railway can detect a Python runtime for the
`briefing-cron` service.

Recommended Railway config:

- Root Directory: `railway-briefing-cron`
- Start Command:
  `python -c "import os,urllib.request as u; r=u.Request(os.environ['BRIEFING_CRON_URL'], method='POST', headers={'X-Cron-Secret': os.environ['INTERNAL_CRON_SECRET']}); print(u.urlopen(r).read().decode())"`
- Cron Schedule: `30 0 * * *`

Required service variables:

- `INTERNAL_CRON_SECRET`
- `BRIEFING_CRON_URL`
