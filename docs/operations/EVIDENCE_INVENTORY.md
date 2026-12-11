# Personal evidence inventory

Choose a specific personal project or portfolio directory. Use `--counts-only` to see totals without printing candidate paths, hashes or the root fingerprint.

```powershell
uv run --locked python -m backend.app.evidence_inventory --root 'C:/path/to/personal/project' --counts-only
```

## Scan and resume by folder

Use `--segment` for one folder below the root. Write its path with forward slashes. Use `--shallow` for direct files in either the root or the selected folder. Each scope has its own limits and manifest. When a scan reaches a cap, run a shallow scan for direct files and scan selected subfolders separately. If a scope is still capped, retain the partial status in your review.

The scan looks for supported document formats with relevant filenames, including READMEs, technical documents, project reports, résumés and educational certificates. It skips hidden or linked entries, credential files, archives, generated files, browser profiles and known company locations. Each run checks at most 5,000 entries, eight directory levels below the selected folder and 300 candidate files. Each candidate must fit the 10 MiB upload limit, and the run reserves at most 64 MiB for hashing.

The full JSON preview contains project-relative paths, SHA-256 digests and byte counts. Keep it in a private local folder outside the checkout and shared or synced locations. Save a separate successful manifest for each scope. To compare after a pause, use the same project root and `--segment` and `--shallow` settings. Original inventory manifests still work for a recursive root scan.

```powershell
$project = 'C:/path/to/personal/project'
$segment = 'docs/Design'
$baseline = 'C:/owner-data/evidence-inventory/design-baseline.json'
$current = 'C:/owner-data/evidence-inventory/design-current.json'

uv run --locked python -m backend.app.evidence_inventory --root $project --segment $segment > $baseline
# Check that the command exited successfully before using the saved file.
uv run --locked python -m backend.app.evidence_inventory --root $project --segment $segment --prior-manifest $baseline > $current
```

The comparison reports new paths, changed bytes, unchanged files and duplicate hashes within the current scope or against its baseline. `complete` is false when the scan hits a limit or cannot inspect an entry. A complete comparison lists previously observed paths no longer in the eligible candidate set as `removed_paths`. The removal count and list are `null` if the current scan is incomplete or there is no prior manifest. A partial baseline covers only candidates it recorded. Inventory changes affect the preview alone.

## Review and upload one file

Open the selected personal document locally and confirm that its contents can be used and accurately support your own work. Keep company work reports outside this inventory until company policy permission is established.

Before upload, recheck that the selected file still matches the manifest you reviewed. Use its exact project-relative candidate path and the same scope settings. The command prints only a match result and exits with status 2 on a mismatch or unreadable selection. Refresh the scoped manifest and review the file again if it changes.

```powershell
uv run --locked python -m backend.app.evidence_inventory --root $project --segment $segment --prior-manifest $current --check-file 'docs/Design/Architecture.md'
```

In **Evidence Library**, choose **Select evidence files** and select that file or other reviewed files from the same project. Declare each source as personal or public and permitted to use, or exclude it as restricted or uncertain. **Check selected files** hashes the eligible selections in the browser and compares them with one another and with the saved active versions. The file bytes stay in the browser until you choose **Import**. Each selection supports up to 12 files, 10 MiB per file and 32 MiB of eligible files in total.

Use **Review source** beside a saved or matching file to open its exact version. Review a supporting passage and add a fact. Use **Verify** only after confirming that fact and its active source. The saved version records the operator’s personal or public classification. It carries no filesystem path or origin URL, grants no disclosure permission and does not verify a claim.

## Import a permitted public GitHub README

Set `EVIDENCE_GITHUB_REPOSITORIES` in the API process environment to a comma-separated list of exact repositories you have permission to use. Leave it unset to hide remote intake. The service reads only public READMEs from this list and presents at most 64 KiB per README.

In **Evidence Library**, choose a repository and **Preview README**. Check the commit, original text and your permission to reuse it. Confirm the permission checkbox and choose **Import README**. The import checks the commit and SHA-256 again. If either changed, preview the current README before proceeding.

Changed bytes become a new version in the active repository document. Repeating the exact import reopens its existing version. Two approved commits with identical bytes share a version and retain both immutable source witnesses. The saved preview displays the latest witnessed origin for those bytes. Retire the document to remove it from active evidence selection. A portable JSON archive carries the source bytes but grants no authority to restore a GitHub witness. [GitHub evidence decision](../decisions/ADR-0040-approved-github-evidence.md).

## Review several saved documents

Under **Bulk fact review**, select up to six active documents and choose **Review fact suggestions**. The workbench checks the most recent saved version for each selected document. Check each excerpt before selecting it. **Save selected facts** saves up to 12 selected passages in one transaction. If any selected source is stale or unavailable, refresh the previews before retrying. New facts remain unreviewed. Open the saved fact and its source before choosing **Verify**.

## Employer contributions

Keep company reports and exports out of the personal inventory until the employer allows their use. If you can disclose a contribution without the underlying material, create a short local note in your own words. State your personal role, the task, and only outcomes you can substantiate and disclose. Leave out client or colleague names, restricted technical details, and unsupported team metrics. Review the note before upload. A note is a candidate declaration. Verification requires a separate review of what the source actually supports. [Application evidence rules](../application-safety-policy.md).
