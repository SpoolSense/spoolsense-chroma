# filamentcolors.xyz API notes

Research for issue #6, checked 2026-12-03. These notes use the upstream README,
current `master` source and a successful full live swatch fetch. The live
snapshot returned 2,258 swatches over 23 pages, including 1,250 with Lab values,
1,008 without Lab, and 729 with transmission-distance values. The importer keeps
the original payloads in the local database; no downloaded data is tracked.

## Verified in upstream documentation and source

- API root: `https://filamentcolors.xyz/api/`. Public read endpoints include `/swatch/`, `/manufacturer/`, `/filament_type/`, `/pantone/`, `/ral/`, and `/version/`. The upstream README asks API users to credit the project and cache data; it says the service is rate limited and server costs are paid by the maintainer. It does not publish a numerical request quota. [Upstream README](https://github.com/itsthejoker/filamentcolors.xyz#the-api)
- Swatches use page-number pagination: default 15 rows, `page_size` accepts up to 100, and responses include a `next` link while more pages remain. Upstream additionally marks the last page with a configured flag. Follow `next` links rather than assuming page counts. [Pagination and view source](https://github.com/itsthejoker/filamentcolors.xyz/blob/master/filamentcolors/api/views.py#L52-L61)
- Documented filters: `q` or `f` searches color name, manufacturer name, and filament type; `manufacturer__slug` and `filament_type__parent_type__slug` accept `__in`; `td` accepts a `min-max` range. The source also exposes filters for IDs, manufacturer name/ID, color name, published state, color family and parent filament type, plus aliases `mfr`, `ft`, and `cf`. `published=true` is applied by default. [Upstream README](https://github.com/itsthejoker/filamentcolors.xyz#searching-and-filtering-swatches) · [Swatch filters](https://github.com/itsthejoker/filamentcolors.xyz/blob/master/filamentcolors/api/views.py#L35-L80)
- Current source defaults swatch order to descending `date_published`, then descending `id`; `m=type` and `m=manufacturer` change ordering. The README also documents `m=color` and `m=random`. Do not use random/color ordering for a resumable import. [Swatch query behavior](https://github.com/itsthejoker/filamentcolors.xyz/blob/master/filamentcolors/api/views.py#L82-L130)
- Swatch serialization includes `id`, `slug`, nested `manufacturer` (`id`, `name`, `website`), `color_name`, nested `filament_type` (`id`, `name`, hot-end/bed temps and nested parent type name), `color_parent`, `alt_color_parent`, `hex_color`, `lab_l/a/b`, `td`, `td_range`, and other metadata. Lab fields are set to `null` when upstream marks Lab as computed; preserve nullable values. [Serializer](https://github.com/itsthejoker/filamentcolors.xyz/blob/master/filamentcolors/api/serializers.py#L69-L163)
- Correction to the project brief: current upstream API source does include `td` and `td_range` fields. The values are nullable; the serializer calls model helpers to produce them, and the swatch queryset annotates calculated TD before serialization. This does not establish that every swatch has a measured TD or clarify a measurement protocol. [Serializer](https://github.com/itsthejoker/filamentcolors.xyz/blob/master/filamentcolors/api/serializers.py#L81-L95) · [TD queryset annotation](https://github.com/itsthejoker/filamentcolors.xyz/blob/master/filamentcolors/api/views.py#L82-L98)
- The inspected source suggested a leading `#`, but the live swatch API returned bare six-digit `hex_color` values. The importer accepts both forms and stores canonical `#RRGGBB`. Live responses also include `published`, `is_available`, `date_added` and `date_published`. [Swatch API](https://filamentcolors.xyz/api/swatch/?page_size=2) · [Serializer](https://github.com/itsthejoker/filamentcolors.xyz/blob/master/filamentcolors/api/serializers.py#L110-L163)
- `/version/` returns `db_version` and `db_last_modified` (Unix timestamp). Source describes `db_version` as a breaking-schema counter and calculates `db_last_modified` from the newest swatch `date_added`. This is a whole-database freshness signal, not a per-record change cursor or incremental feed. Re-fetch all pages when it changes; do not infer that updates to existing records are detectable from this timestamp. [Version endpoint source](https://github.com/itsthejoker/filamentcolors.xyz/blob/master/filamentcolors/api/views.py#L288-L295) · [Upstream caching guidance](https://github.com/itsthejoker/filamentcolors.xyz#please-cache)
- Swatch endpoints have burst and sustained anonymous throttles configured, but the actual rate values are in deployment settings and were not established from the inspected source. [Throttle classes](https://github.com/itsthejoker/filamentcolors.xyz/blob/master/filamentcolors/api/throttles.py)

## Not established

- The current `db_version` value and whether every production behavior matches repository `master`. The implemented sync uses a daily TTL and full snapshots, not version-based change detection.
- A supported `fields`/sparse-field parameter. The inspected serializer emits a fixed field list; there is no source evidence that field selection is supported. Keep the raw response and tolerate added or missing nullable fields.
- A per-record `updated_at`, `modified_since` filter, cursor pagination, ETag/Last-Modified behavior, or an endpoint for incremental changes. The inspected source shows none; confirm with the maintainer before depending on incremental sync.
- Numerical rate-limit thresholds, retry headers, or a published service-level guarantee.
- Whether all Lab values are measured under one protocol/illuminant. The API distinguishes computed Lab by returning null, but the inspected API contract does not expose a measurement provenance field.

## Suggested local representation

Keep the upstream payload verbatim (JSON) and normalize only fields needed for search and color calculations:

| Local field | Upstream source | Notes |
|---|---|---|
| `source_id` | `id` | Stable upstream identity; unique with source name. |
| `source_slug` | `slug` | Optional locator, not a replacement for ID. |
| `manufacturer_id`, `manufacturer_name` | `manufacturer.id`, `.name` | Retain source ID and display name; nested object may be null. |
| `filament_type_id`, `filament_type_name`, `parent_type_name` | `filament_type.id`, `.name`, `.parent_type.name` | Store source labels as received; normalize separately for filtering. |
| `color_name`, `color_family`, `alt_color_family` | `color_name`, `color_parent`, `alt_color_parent` | Preserve original spelling/codes. |
| `hex` | `hex_color` | Store canonical `#RRGGBB` text; do not treat as measured Lab. |
| `lab_l`, `lab_a`, `lab_b` | same | Nullable; null means unavailable/computed-hidden per serializer. Keep values as decimal numbers. |
| `td`, `td_min`, `td_max` | `td`, `td_range` | Nullable; separate range endpoints if present. |
| `published`, `is_available` | same | Booleans from source; public listing defaults to published. |
| `source_date_added`, `source_date_published` | same | Preserve timestamps and their meaning; not a reliable update cursor. |
| `raw_json`, `fetched_at` | local | Raw source record and local sync timestamp for audit/reprocessing. |

For polite sync, cache responses and use `/version/` as an early signal to refresh when its pair changes, but do not use an unchanged pair as the only reason to skip forever: the source defines `db_last_modified` from the latest `date_added`, so edits to existing rows may not advance it. Use a configured TTL for periodic full refreshes as well. On refresh, fetch the collection with `page_size=100` following `next`, use deterministic ordering, add a delay between requests, and apply bounded backoff on throttling/errors. This is a recommendation derived from the published cache guidance and pagination; it is not an upstream incremental-sync feature.
