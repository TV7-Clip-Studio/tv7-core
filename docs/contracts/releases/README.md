# Producer release packages

A private producer hands TV7 a versioned package containing one master, derived
clips, optional library references, a creative brief and destination references.
The public implementation stays producer-neutral. Source media, actual campaigns,
account configuration and project-specific recipes live in the consuming workspace.

## Import and review

The [v1 schema](release-package-v1.schema.json) is generated from Backend's
ReleasePackage model. The [synthetic package](../../../examples/releases/package.json)
illustrates the shape. Replace its paths and example checksums before using
real media. Backend validates references as metadata and never opens a local
path or fetches a package URL.

An authenticated caller sends an object with creator_profile_id and package to
POST /api/v1/campaigns. The owner, creator profile, producer namespace and release ID
identify the campaign. An identical normalized package is repeat-safe.
Changed input requires the next package revision. Replacing a package clears
its saved TV7 content reviews and proposed dates.

GET /api/v1/campaigns accepts creator_profile_id and returns that owner's campaigns.
GET /api/v1/campaigns/{id} returns one owned campaign. Foreign campaign IDs return
404. Account references are normalized to a platform prefix, with lowercase
Instagram/TikTok handles. Historical posts carry producer_record provenance.
Importing one establishes the producer's assertion, without claiming a fresh
provider verification.

Studio's project workspace imports the same JSON and separates producer evidence
from TV7 content review. The default view is a large player and a selectable video
strip. Release proposals and technical evidence live in separate tabs.

Media bytes are registered separately with the local Engine. POST
/v1/project-assets/{sha256} accepts one MP4/M4V upload, verifies the declared hash
and atomically registers a managed copy. No path is supplied by this API. GET on
the same address streams the managed file with byte-range support; /thumbnail
returns a cached representative frame and /info resolves an Engine-owned source
for the existing editor. Limits are 512 MiB per upload. Failed or cancelled
uploads remove their partial file; addresses survive Engine restart.

Agents can connect package files through the portable MCP bridge with explicit
local read roots. Studio also offers a single project media-folder connection
and a selected-video relink fallback. Once connected, previews resolve by hash
without another file picker, including after reload. Browser development streams
directly; token-protected clients use authenticated blob playback. Large-file
native streaming and signed playback capabilities remain future work. Media stays
on the local device, and Backend still stores only package metadata in this path.
Refresh projects also retries local media discovery after an agent handoff.

## Review and proposed dates

PUT /api/v1/campaigns/{id}/reviews requires expected_version, asset_id, sha256,
watched, listened, story_and_style, notes and accepted. Acceptance requires all
three review checks and binds to the current asset hash. Content acceptance
does not authorize publication.

POST /api/v1/campaigns/{id}/propose takes expected_version and start_date. It fills
free future noon/evening slots in the package IANA timezone, preserving existing
campaign dates and skipping media already reserved at the same destination.
Assets with producer receipts for every target are excluded. A partially
published asset reserves dates only for its remaining destinations.

PUT /api/v1/campaigns/{id}/dates takes expected_version and a dates object mapping
asset IDs to future timezone-aware timestamps. Null removes a proposed date.
Dates apply to the remaining selected destinations for that asset. Past dates,
unknown assets and already-recorded complete releases are rejected.

Each successful mutation increments the server version. Stale writes return
409. Database uniqueness protects destination/time and destination/media
reservations from competing campaign writes. These reservations are scoped to
the TV7 owner and creator profile. Consumers should avoid mapping the same
provider account to unrelated profiles that schedule independently.

## Current boundary

Responses explicitly report execution as planning_only. Campaign planning does
not initiate uploads, modify existing provider objects or create executable
PublishJobs. Existing YouTube upload/verification/rescheduling routes and the
publishing worker retain their previous behavior. Legacy Studio local plans and
existing provider job reservations have not been migrated into campaign slots.

YouTube destination readiness reflects a matching credential record for the owner
and profile, without claiming refreshed OAuth or a live provider check.
Instagram/TikTok report adapter_pending. Every campaign destination currently
reports dispatch_enabled false.

## Next integration slice

Before dispatch, link a campaign asset/destination to an existing upload or
PublishJob receipt using its owner, account identity and content hash. Reconcile
provider identity, processing and schedule state. Import existing reservations
before allowing the new campaign dispatcher to reserve against them.

Persist desired schedule revision separately from the observed provider result.
Rescheduling should change the existing object and retain its history. Handle
unknown outcomes before retrying. Use the existing authorization and upload
services. Preserve account/profile isolation and keep credentials out of
packages and public fixtures.

A later dispatcher should require exact content acceptance and separate release
authority before execution. Test private delivery, rescheduling, cancellation,
concurrent writers and recovery before enabling public release. The creative
workflow and review evidence are described in
[Making a TV7 clip](../../workflows/clip-production.md).

## Development

Apply Backend migration a61c930e5b42 with Alembic. The migration creates
release_campaigns and campaign_slots. Run Backend tests/test_campaigns.py for
owner/profile isolation, import idempotency, revision invalidation, date rules
and a concurrent SQLite reservation race. PostgreSQL runtime concurrency and
live provider reconciliation remain separate integration checks.
