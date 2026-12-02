# Branch protection commands (run after creating the GitHub remote)

Replace `OWNER/REPO`. Requires `gh` authenticated with admin rights. **Not yet applied** (no remote exists).

```bash
for b in main develop; do
gh api -X PUT "repos/OWNER/REPO/branches/$b/protection" --input - <<'JSON'
{
  "required_status_checks": {"strict": true, "contexts": ["backend-quality (3.12)", "frontend-quality", "security", "build-validation"]},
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
