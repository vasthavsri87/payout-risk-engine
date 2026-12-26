# Publish from Windows

1. Extract the archive and open the directory containing README.md and compose.yaml in VS Code.
2. Sign in to [GitHub](https://github.com/new) as vasthavsri87. Create an empty repository named **payout-risk-engine**. Choose your preferred visibility. Leave the README, license and .gitignore options unchecked.
3. Open the VS Code terminal in the extracted project folder. Run the following commands in Git Bash or PowerShell.

```sh
git init -b main
git add .
git status
git commit -m "Build payout triage, human approval and dispute recovery workflows"
git remote add origin https://github.com/vasthavsri87/payout-risk-engine.git
git push -u origin main
```

Before committing, check that the two hidden files .gitignore and .dockerignore and the .github/workflows folder were included. The data directory, .env and .venv should stay out of the commit. If Git requests your name or email, set them using git config user.name and git config user.email, then repeat the commit step. Finish browser authentication if prompted.

4. Visit [the repository](https://github.com/vasthavsri87/payout-risk-engine) and open the Actions tab. The test workflow brings up disposable databases and checks the API. It needs no repository secrets. If the repository name is taken, use another empty repository and update the remote URL. Avoid force pushing.
5. Suggested description — Simulated trading payout triage with XGBoost scoring, LangGraph approvals, PostgreSQL checkpointing and Redis duplicate protection.

Suggested topics include python, fastapi, langgraph, xgboost, redis, postgresql, human-in-the-loop and risk-management.
