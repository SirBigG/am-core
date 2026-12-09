# International category SEO publication

## Baseline

At `1a254099d`, `Category` owns the taxonomy and stable slugs, and `CategoryTranslation` provides field-level Ukrainian fallback. An editor's save makes a translation publicly visible immediately. Category canonical tags point to the Ukrainian URL. Category pages lack hreflang, and the sitemap includes Ukrainian parent and catalog routes. Articles and FlatPages own their localized SEO independently.

The root category uses `categories-root`. A parent uses `parent-category-index` and a catalog uses `posts-list-view`. Old parent and catalog paths redirect in the same locale. The current Ukrainian Crop Hub layout and localized category layouts have separate rendering paths.

## Eligibility and compatibility

`CategorySEOConfiguration` owns the opt-in for each site, category and locale. Migration creates an empty table with default denial. A Ukrainian category needs an active taxonomy path and an accessible canonical route. Existing Ukrainian discovery ignores the new opt-in. The sitemap includes Ukrainian root category routes as well as canonical parent and catalog routes.

For localized pages, a site policy record supplies an explicit active flag and locale allowlist. An absent policy uses Django's configured content languages. An absent category or ancestor visibility row allows normal discovery, while an explicit hidden row vetoes the localized variant. These site policies are read-only to SEO controls. The article publication resolver keeps its existing defaults and is shared for evaluating article content.

An eligible secondary locale needs a translated name, site and language availability, an explicit opt-in, and rendered translated content. Root pages can qualify with a translated introduction. Parent lists qualify from visible publications in immediate child categories. Catalogs qualify from their own eligible publications, and Guide Hubs qualify from active, visible placements. A published translation in an unrelated descendant or an unplaced guide article cannot qualify a page.

Canonical paths come from Django's named public routes. The shared batched resolver supplies both HTML and the sitemap. Filtered URLs and localized first-page list duplicates receive `noindex,follow`. Ukrainian list canonicals retain their existing paths. Localized later pages reverse the matched list route with the validated parent and child slugs, keeping the locale and resolved page number. Later list pages stay outside first-phase sitemap and hreflang groups. Revocation or deletion removes all alternate references. An ineligible localized URL still opens, with a Ukrainian canonical for fallback-only content or a localized canonical when it contains substantive translated content.

The one-segment category landing serves parent categories. Requests for roots or catalog categories at this route receive 404. Registered historical redirects and Ukrainian Crop Hub routing run before this check.

Indexing approval belongs to the site, category and locale. Deleting a translation removes the language from discovery while preserving that approval. A recreated translation becomes eligible again when it meets all indexing requirements. Editors can revoke the approval through the SEO controls.

SEO records can be removed by the cascade from an authorized category or subtree deletion. Staff can cascade SEO records scoped to the current site. Superusers can delete global taxonomy nodes that have SEO records on multiple sites. Django still checks category permissions, related-object permissions and protected objects. Editors revoke individual approvals through the indexing toggle.
