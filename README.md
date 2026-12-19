# SCA Social Media Manager

Standalone social operations for Sligo Combat Academy. This checkout has no production credentials. Fresh databases start paused, with publishing off and AI allowances set to zero. No test posts are required.

## Local development

Use Python 3.12, FFmpeg and ffprobe with libx264, AAC and libass, and fonts-dejavu-core on Debian. Run commands in the repository root. Django templates and vanilla JS provide the UI. No Node compilation or TypeScript is required.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py collectstatic --noinput
gunicorn club.wsgi --bind 127.0.0.1:8137
# In another terminal, with the same environment
python manage.py worker
```

Open http://127.0.0.1:8137/ and use your new owner account. Local defaults are SQLite and ./private. Use a fresh PostgreSQL DATABASE_URL for concurrency. The local secret is deliberately unsuitable for public access. Never expose a development instance.

```sh
ruff check .
ruff format --check .
python manage.py check
python manage.py makemigrations --check
python manage.py test -v2
node --check social/static/ui.js
docker build -t sca-manager .
docker run --rm --network none sca-manager python manage.py test
```

For smoke.py use a separate Playwright installation, Chromium at CHROME or /usr/bin/chromium, a disposable superuser named smoke with password from SMOKE_PASSWORD, an isolated database at default AI frequency of four, and Gunicorn on port 8137. This test changes the posting targets. Use synthetic data. Never run with live credentials.

## Isolated Railway deployment

1. The target GitHub identity is SligoCombatAcademy. Create an empty private repository named sca-social-media-manager and grant the Railway GitHub app access to it. From the extracted source use git init -b main, git add ., git commit -m "Initial SCA social manager", git remote add origin https://github.com/SligoCombatAcademy/sca-social-media-manager.git and git push -u origin main. Skip init and commit if using the provided Git checkout or bundle.
2. An active Railway workspace is required. Create a **new** project named SCA Social Media Manager in the club workspace. Keep the existing cheerful-determination project, service, domains, volume, membership and Stripe credentials entirely separate.
3. Add PostgreSQL, a private Railway bucket, and two Dockerfile services from the new main branch. Choose appropriate data residency and review transfer arrangements. Give each service the same database, bucket credentials, application secrets and public origin. Use ROLE=web and ROLE=worker. Give only web a public domain. Set its health path to /health and pre-deploy command to python manage.py migrate --noinput. Deploy web before worker. The worker starts via the same image, with no public port or HTTP health check. Monitor its heartbeat on Overview. Start with one worker, then scale only under approved spending and resource limits.
4. Set the following as Railway service variables. Generate independent random secrets in a password manager or a secure local terminal. Keep them out of source, logs and chat.

|Variable|Use|
|---|---|
|PRODUCTION|1. Also automatically enabled by RAILWAY_PROJECT_ID|
|SECRET_KEY|Stable Django signing secret, at least 64 random characters|
|HOSTS|Comma-separated hostnames including the generated public hostname and healthcheck.railway.app, no schemes|
|PUBLIC_URL|Exact public HTTPS origin with no trailing slash|
|DATABASE_URL|Private PostgreSQL connection reference|
|AWS_STORAGE_BUCKET_NAME, AWS_S3_ENDPOINT_URL, AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_REGION|Private bucket name, S3 endpoint with scheme, access key, secret and region, normally auto|
|TOKEN_KEY|Fernet key, generated using python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"|
|IG_ID, IG_SECRET, IG_VERSION|Instagram app ID, Instagram app secret and enabled Graph version, default v27.0|
|XAI_KEY, XAI_MODEL|Optional API secret and vision model, default grok-4.7. Verify account entitlement|
|AGENT_READ, AGENT_WRITE|Different random bearer values, each at least 32 random bytes|
|SITE_SECRET, SITE_URL|Dedicated shared HMAC key and fixed HTTPS receiver URL on the website agent|

5. Use Railway SSH in web and run python manage.py createsuperuser interactively. Confirm production HTTPS, cookies, DATABASE_URL, sign-in, worker heartbeat and /health. Run python manage.py check --deploy. Ensure the proxy strips spoofed forwarding headers. Keep query strings, OAuth codes and signed asset URLs out of access logs. Apply shared edge limits for login, API traffic and file uploads. Built-in throttles are per web process.
6. In Integrations, inspect configuration. In Brand profile, set actual logo, style, calls to action, comma-separated blocked words, brand restrictions and operating instructions. Add coaches in Coaches. For iPhone use Safari → Share → Add to Home Screen on /upload. This is an online portal. Coaches can upload and see footage requests. They cannot browse the library or access admin functions.
7. Test a synthetic JPEG, two-image carousel and 4–10 second MP4. Confirm permission on the test data, set a future post with a caption and resume the agent with publishing still disabled. Verify the original, edit, cover, job completion and calendar, redeploy both services and check persistence. Inspect logs. Remove synthetic posts and media. Review the privacy and cost controls before any real uploads. Enable live publishing separately only after owner authorisation. Emergency pause prevents new generation and dispatch. A request already transmitted to a provider may complete.

## Runtime and data

- club/settings.py selects production security, WhiteNoise, shared PostgreSQL and S3. social/models.py defines Control, Media, Post, Campaign, Record and Job. Three versioned migrations are included. Record holds audit, usage, instructions, messages, research, strategy and reports. The owner is a Django superuser. All other enabled users have coach-only access.
- social/actions.py handles owner mutations. Europe/Dublin wall time is used for scheduling. A weekly slot record references its post, including cancelled or manually changed slots. Changes supersede automatic future slots. A 15-minute dispatch window and 30-minute publication separation limit catch-up. Dense requests can leave excess slots unfilled. Campaign frequency is additive. Empty media slots wait for suitable assets. Manual posts can use owner-written captions with paid features off.
- The worker polls every 30 seconds between jobs. Claims serialize on Control using PostgreSQL row locks. Jobs have stable keys, 40-minute leases, five attempts, exponential backoff and provider/subprocess timeouts. Rendering slots cap concurrent render claims. Running another worker does not create another agent conversation. Monitor long renders against the lease. A job that exhausts retries can be restarted from Agent activity after fixing its cause.
- Originals are SHA-256 deduplicated and stored separately. Uploads are sequential multipart transfers up to 1 GB per file with progress. Proxy size, timeout and temporary disk limits also apply. Supported photos are JPEG, PNG and WebP. Convert HEIC first. Explicitly confirm usage and audio rights. Mark junior or uncertain media and require a guardian permission reference. No junior frames or speech are submitted to xAI. Age is declared by uploaders. Do not put personal information into text instructions, captions, facts, references or campaigns. Notes and guardian references stay out of generation prompts.
- Pillow handles formatted text, colour and contrast, logo, collage, solid backdrop flood-fill cutout and individual carousel headings. Cutout is for flat backgrounds. Lesson supports a heading for each photo. FFmpeg samples five video frames, trims around the selected highlight, mixes up to four clips with fades and alternate slow motion, and renders 1080×1920 H.264/AAC at 30 fps plus cover. Use one licensed soundtrack or original audio. Word captions require xAI STT and are skipped for junior clips and replacement audio. Inspect previews for crops and lettering. No Instagram music catalogue access is assumed.
- Social account snapshots and media insights run every six hours when linked. Metrics depend on provider access. Reach summed across posts may double-count people. Retention and historical impressions are unavailable where unsupported. The rolling 56-day strategy compares mean interactions per 100 reached accounts, requires five measured posts per compared format and a 15% lead for one extra slot. Automatic times alternate lunchtime and evening. Weekly reports are stored for the preceding Dublin Monday–Sunday week. Website totals and tracked links are contextual evidence, never proof that a particular post caused a registration.

## Instagram and Grok

Use a Meta developer app with Instagram API with Instagram Login. Configure the exact redirect PUBLIC_URL/callback and eligible professional account. Use a Business account for Stories. Request instagram_business_basic, instagram_business_content_publish and instagram_business_manage_insights. Complete any App Review, verification, privacy URL, data deletion and test role requirements in Meta. Use Integrations → Link Instagram. Code exchange is server side. Access tokens are encrypted with TOKEN_KEY and refreshed after 40 days on a collection job. Re-linking resets live permission. Keep the encryption key backed up separately.

Only validated renders have time-limited signed fetch URLs. Containers are polled before publication. A committed Sending state precedes media_publish. If delivery is ambiguous, automated sends are held until reconciliation checks the container. Never blindly replay a publish. If Meta cannot confirm, inspect Instagram and the container manually. A confirmed publication can have an empty remote ID when a unique match is unavailable. A held Sending record requires operator investigation. An expired or rejected container enters Review. Native Story stickers and countdowns are replaced by rendered text.

For xAI, review processor terms, set provider-side spending caps and load XAI_KEY. Select a model with Responses vision support. Set daily and monthly USD limits, a positive conservative per-request reserve in US cents and research interval in Settings. Each call reserves its estimate transactionally before dispatch, including retries. Actual invoices may differ. Zero budgets block paid calls. Zero research days disables web research. AI analysis, copy, verification, subtitles and research share the limits. Usage records include provider token metadata where returned. Per-post estimates cover direct render jobs, excluding shared research and asset analysis. Example arithmetic only, 100 requests at a 5-cent reserve use $5 of internal allowance. Railway compute, networking, PostgreSQL, edited storage and vendor invoices are outside this meter. Storage limit covers original file bytes.

In Grok Bot add a remote custom MCP server at PUBLIC_URL/mcp using Streamable HTTP and the custom header Authorization with value Bearer followed by a space and AGENT_READ. Use secure secret entry. Verify initialize, tools/list and dashboard. Authorise a separate write connector with AGENT_WRITE only for trusted owner workflows. The write credential includes read access. Avoid duplicate planning routines. Reports are available on demand. No proactive delivery is assumed.

Official references checked during implementation include [Grok Bot MCP](https://docs.grok.com/grok-bot/mcp.md), [vision](https://docs.grok.com/developers/model-capabilities/images/understanding.md), [speech](https://docs.grok.com/developers/model-capabilities/audio/speech-to-text.md), [Instagram Login](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-instagram-login/business-login.md), [publishing](https://developers.facebook.com/docs/instagram-platform/instagram-api-with-instagram-login/content-publishing/) and [insights](https://developers.facebook.com/documentation/instagram-platform/insights.md). Live provider compatibility remains to be verified.

## API and website adapter

GET /openapi.json describes JSON POST operations at /api/{tool}. Send Authorization as for MCP. Read operations include dashboard, analytics, reports, media, calendar, instructions, campaigns, costs, messages and research. Use {} for dashboard or reports. Examples of write bodies follow. IDs and form fields are strings except the media array.

```json
{"field":"total","value":"5"}
{"format":"Reel","at":"2030-03-20T18:30","media":[1,2],"style":"Overlay"}
{"text":"Prioritise grappling technique this week","days":"7"}
{"type":"facts_request","text":"Send current public class times and availability"}
```

Use frequency, post, instruction and website respectively. Agent-created posts require empty copy fields for server generation and review. For campaign use name, objective, start and end as YYYY-MM-DD, weekly and status Active, Paused, Full or Cancelled. Other fields are optional. Pass id to edit. Use pause with {}. The API cannot enable live publishing, resume the agent, change budgets, bypass consent or run shell commands.

The existing site runs an Express backend with SQLite. No public external agent contract was identified in the inspected server routes. The following adapter must be installed or mapped on the website-agent side. Never route it to membership, payment or registration write endpoints.

- Send JSON POST /site/events with X-Time as Unix seconds and X-Signature as lowercase hex HMAC-SHA256 using SITE_SECRET over ASCII timestamp, a dot and the exact raw body bytes. Allow at most five minutes of clock drift. Reuse an immutable unique id when retrying, refreshing the signature. A successful response contains ack equal to the original id. Reusing an ID for changed content fails.
- Send public facts at least daily and immediately on change. Each facts payload replaces the current snapshot and expires after 24 hours. The available array is a positive list of confirmed social campaign IDs. Include an offer only when confirmed. Cancelled IDs halt their campaigns. Optional story can be class, cancellation, programme, event or competition. An event trigger requests a separate image Story if the upcoming time is clear and the trigger quota permits.
- Outgoing facts_request, landing_request, results and completed messages use the same signature and require HTTP 200 with matching ack. Keep receiver tasks idempotent and send a separate completed event referencing task. Incoming data never automatically sends a reply beyond the acknowledgement. Supply only public or aggregate fields.

```json
{"id":"unique-snapshot","type":"facts","text":"Verified public information from the site","available":[3],"cancelled":[4]}
{"id":"unique-summary","type":"totals","visits":120,"enquiries":6,"registrations":2}
{"id":"unique-completion","type":"completed","task":"outbound-id","text":"Landing page prepared"}
```

These examples are synthetic. Disable any use of personal data. Keep future lead workflows separate. A future adapter may accept consented inbound events with provider ID, timestamp, policy window and minimum necessary contact reference, deduplicate by event ID, then submit an authorised task. No DM, comment reply, lead processing or bulk messaging endpoint is enabled.

## Operations, privacy and limitations

Back up PostgreSQL and private objects together, encrypt backups, retain keys separately and rehearse a restore into an isolated project with publishing disabled and credentials removed. Reconcile missing objects and outstanding Sending records before enabling a restored system. Periodically review staff access, processor agreements, lawful basis, guardian records, retention policy, data residency and data subject requests under GDPR. This build has no compliance certification. Withdrawal through the library blocks reuse. Delete permanently removes originals and referenced renders. Published copies on Instagram, cached copies, textual history and backups require separate follow-up. Retention defaults to off and applies to originals plus linked renders. Unreferenced objects from interrupted writes need periodic review.

Inspect Agent activity for failed jobs. Check worker logs, FFmpeg, disk capacity, provider entitlements, bucket access and clock sync. Check Settings and monthly usage before retrying budget failures. For a stale campaign refresh the website snapshot and regenerate held manual content explicitly. For suspected compromise pause, disable live publishing, revoke provider access, rotate credentials, invalidate sessions and audit recent jobs.

Remaining limitations include non-resumable uploads, a bounded library and calendar result list, no automated semantic background segmentation, sampled highlights, no direct video-model dependency, no native Story interaction controls and no proven provider delivery. Model review reduces factual risk but does not guarantee correctness. Owner-entered copy relies on owner verification. Optimisation uses a conservative format rule and experiments, without a causal conversion model. No real-world audience or registration outcomes were measured.

## Public dashboard switch

PUBLIC_DASHBOARD_ADMIN=1 on web gives all visitors admin access, including media deletion and publishing settings. Clear this variable and redeploy to restore sign-in. API and webhook credentials remain required. Avoid sensitive uploads and live credentials while public.
