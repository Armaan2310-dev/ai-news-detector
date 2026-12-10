+# Rekkod AI — News Evidence Review

A Flask app for checking a claim, headline, article link, or news screenshot against current reporting. It uses a compact NewsAPI search, ranks returned articles by topic overlap, and summarizes publisher variety and dates. An optional Google Fact Check Tools lookup can find previously reviewed claims. A legacy TF-IDF/Naive Bayes model is shown only as a low-weight text-pattern clue.

The app does **not** issue a true/false verdict. Search results can be incomplete or unrelated, publisher count is not a credibility score, and a model trained on older articles can be confidently wrong about a short claim. Open the source links and compare the exact claim, date, and publisher rating.

## Deploy to Render

This repository includes a Render Blueprint (\`render.yaml\`) and a Dockerfile. Docker installs Tesseract OCR and the Python packages.

1. Push the project files to GitHub. Keep \`model.pkl\`, \`vectorizer.pkl\`, \`Dockerfile\`, and \`render.yaml\` in the repository root.
2. In Render, select **New → Blueprint**, connect the repository, and apply the Blueprint. Or create a **Web Service** from the repository and choose **Docker**.
3. In the service's **Environment** settings, add \`NEWSAPI_KEY\` with your NewsAPI key.
4. Optionally add \`FACTCHECK_API_KEY\` to enable searches for existing ClaimReview articles. Enable the [Google Fact Check Tools API](https://developers.google.com/fact-check/tools/api) in a Google Cloud project and create an API key for it.
5. Save the environment values and deploy or restart the service.

Keep API keys in service environment settings. Never put them in source code or commit them to GitHub. If a key was previously committed, revoke it and create a replacement.

**NewsAPI plan:** NewsAPI's free Developer plan is for development and testing, not public production hosting. Check its current [pricing](https://newsapi.org/pricing) and [terms](https://newsapi.org/terms) before using a key on a public Render site.

## Local run

Requires Python 3.12, Tesseract OCR, and the packages in \`requirements.txt\`.

\`\`\`powershell
python -m pip install -r requirements.txt
$env:NEWSAPI_KEY = "your-key"
# Optional:
$env:FACTCHECK_API_KEY = "your-google-fact-check-api-key"
python -m flask --app app run
\`\`\`

Open \`http://localhost:5000\`. On Windows, set \`TESSERACT_CMD\` to the full path of \`tesseract.exe\` if Tesseract is not on \`PATH\`.

## Review methods

- **NewsAPI:** Searches up to ten articles using a compact topic query. It reports result count, distinct publishers among displayed articles, recent publication dates, and keyword overlap.
- **Google Fact Check Tools:** Optional lookup of existing fact-check articles and their publisher-provided rating. The rating is shown as published and is not converted into an app verdict.
- **Text model:** Legacy article classifier, shown without a probability because its output is not calibrated for individual claims.
- **Image input:** Tesseract OCR extracts text from the uploaded screenshot before the same searches are run.

\`train.py\` is optional and expects \`Fake.csv\` and \`True.csv\`, which are not included in this repository. Training is not part of deployment.

