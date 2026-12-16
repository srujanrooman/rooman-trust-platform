# Branch protection commands (run after creating the GitHub remote)

Replace `OWNER/REPO`. Requires `gh` authenticated with admin rights. **Not applied.** The repository exists, but GitHub returns HTTP 403 ("Upgrade to GitHub Pro or make this repository public") for branch protection and rulesets on this private repo/plan, so these cannot be enabled until the plan is upgraded or the repo is made public.

```bash
for b in main develop; do
gh api -X PUT "repos/OWNER/REPO/branches/$b/protection" --input - <<'JSON'
{
  "required_status_checks": {"strict": true, "contexts": ["backend-quality (3.12)", "backend-quality (3.14)", "frontend-quality", "security", "build-validation", "ci-summary"]},
  "enforce_admins": true,
  "required_pull_request_reviews": {"required_approving_review_count": 1, "dismiss_stale_reviews": true, "require_code_owner_reviews": true},
  "restrictions": null,
  "required_linear_history": true,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON
done
```
