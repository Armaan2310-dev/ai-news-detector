(function () {
  const MAX_IMAGE_BYTES = 5 * 1024 * 1024;
  let activeMode = "text";
  let uploadedImage = null;
  let latestResult = null;
  let latestQuery = "";
  let toastTimer;

  const form = document.getElementById("analyzerForm");
  const newsInput = document.getElementById("newsText");
  const imageNewsInput = document.getElementById("newsTextImage");
  const urlInput = document.getElementById("urlText");
  const urlKeywords = document.getElementById("urlKeywords");
  const fileInput = document.getElementById("fileInput");
  const errorMessage = document.getElementById("errorMessage");
  const analyzeButton = document.getElementById("analyzeBtn");
  const resultsSection = document.getElementById("result-card");
  const toast = document.getElementById("toast");

  function showToast(message) {
    toast.textContent = message;
    toast.classList.add("show");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () { toast.classList.remove("show"); }, 2600);
  }

  function showError(message) {
    errorMessage.textContent = message;
    errorMessage.style.display = "block";
  }

  function updateCharCount(value) {
    document.getElementById("charCount").textContent = value.length.toLocaleString() + " / 20,000";
  }

  document.querySelectorAll(".mode-tab").forEach(function (tab) {
    tab.addEventListener("click", function () {
      activeMode = tab.dataset.mode;
      document.querySelectorAll(".mode-tab").forEach(function (item) {
        const selected = item === tab;
        item.classList.toggle("active", selected);
        item.setAttribute("aria-selected", String(selected));
      });
      document.querySelectorAll(".mode-panel").forEach(function (panel) {
        panel.hidden = panel.id !== activeMode + "Panel";
      });
      errorMessage.style.display = "none";
    });
  });

  newsInput.addEventListener("input", function () { updateCharCount(newsInput.value); });
  imageNewsInput.addEventListener("input", function () { updateCharCount(imageNewsInput.value); });
  document.getElementById("chooseImage").addEventListener("click", function () { fileInput.click(); });
  document.getElementById("removeImage").addEventListener("click", removeImage);
  document.getElementById("clearForm").addEventListener("click", clearForm);
  document.getElementById("analyzeAnother").addEventListener("click", function () {
    clearForm();
    resultsSection.hidden = true;
    newsInput.focus();
    document.getElementById("analyze").scrollIntoView({ behavior: "smooth", block: "start" });
  });
  document.getElementById("copySummary").addEventListener("click", copySummary);
  form.addEventListener("submit", function (event) {
    event.preventDefault();
    analyze();
  });
  newsInput.addEventListener("keydown", function (event) {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") analyze();
  });

  fileInput.addEventListener("change", function (event) {
    const file = event.target.files && event.target.files[0];
    if (!file) return;
    if (file.size > MAX_IMAGE_BYTES) {
      showError("Choose an image smaller than 5 MB.");
      fileInput.value = "";
      return;
    }
    if (["image/jpeg", "image/png", "image/webp"].indexOf(file.type) === -1) {
      showError("Choose a JPG, PNG, or WebP image.");
      fileInput.value = "";
      return;
    }
    const reader = new FileReader();
    reader.onload = function () {
      uploadedImage = reader.result;
      document.getElementById("previewImg").src = uploadedImage;
      document.getElementById("previewName").textContent = file.name;
      document.getElementById("preview").style.display = "flex";
      errorMessage.style.display = "none";
    };
    reader.onerror = function () { showError("The selected image could not be read."); };
    reader.readAsDataURL(file);
  });

  function removeImage() {
    uploadedImage = null;
    fileInput.value = "";
    document.getElementById("previewImg").removeAttribute("src");
    document.getElementById("previewName").textContent = "";
    document.getElementById("preview").style.display = "none";
  }

  function clearForm() {
    newsInput.value = "";
    imageNewsInput.value = "";
    urlInput.value = "";
    urlKeywords.value = "";
    removeImage();
    updateCharCount("");
    errorMessage.style.display = "none";
    latestResult = null;
    resultsSection.hidden = true;
  }

  function getQueryForCurrentMode() {
    if (activeMode === "url") {
      const rawUrl = urlInput.value.trim();
      if (!rawUrl) throw new Error("Paste an article link first.");
      let parsed;
      try { parsed = new URL(rawUrl); }
      catch (_) { throw new Error("Enter a complete link, such as https://example.com/news/story."); }
      if (["http:", "https:"].indexOf(parsed.protocol) === -1) throw new Error("Use an http or https link.");
      let path = parsed.pathname;
      try { path = decodeURIComponent(path); } catch (_) {}
      const pathTerms = path.split("/").filter(Boolean).join(" ").replace(/[-_]/g, " ").replace(/\.[a-z0-9]{2,5}$/i, " ");
      const hostTerms = parsed.hostname.replace(/^www\./i, "").replace(/\.[a-z]{2,}$/i, "").replace(/[.-]/g, " ");
      return [urlKeywords.value.trim(), pathTerms, hostTerms].filter(Boolean).join(" ").replace(/\s+/g, " ").trim();
    }
    if (activeMode === "image") return imageNewsInput.value.trim();
    return newsInput.value.trim();
  }

  function setLoading(isLoading) {
    analyzeButton.disabled = isLoading;
    resultsSection.setAttribute("aria-busy", String(isLoading));
    document.getElementById("resultStatus").textContent = isLoading ? "Searching…" : latestResult && latestResult.news_search_available === false ? "NLP-only" : "Complete";
    document.getElementById("spinner").style.display = isLoading ? "block" : "none";
    document.getElementById("searchIcon").style.display = isLoading ? "none" : "block";
    document.getElementById("buttonLabel").textContent = isLoading ? "Reviewing…" : "Review evidence";
  }

  async function analyze() {
    errorMessage.style.display = "none";
    let news;
    try { news = getQueryForCurrentMode(); }
    catch (error) { showError(error.message); return; }
    const imageToSend = activeMode === "image" ? uploadedImage : null;
    if (!news && !imageToSend) {
      showError(activeMode === "image" ? "Add a screenshot or enter a claim to review." : "Enter a claim or headline first.");
      if (activeMode === "url") urlInput.focus();
      else if (activeMode === "image") imageNewsInput.focus();
      else newsInput.focus();
      return;
    }

    latestQuery = news || "Text extracted from uploaded screenshot";
    resultsSection.hidden = false;
    resultsSection.scrollIntoView({ behavior: "smooth", block: "nearest" });
    setLoading(true);
    try {
      const response = await fetch("/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ news: news, image: imageToSend })
      });
      const contentType = response.headers.get("content-type") || "";
      if (!contentType.toLowerCase().includes("application/json")) {
        if (!response.ok) {
          throw new Error(`The review service is temporarily unavailable (HTTP ${response.status}). Please try again shortly.`);
        }
        throw new Error("The review service returned an unexpected response. Refresh the page and try again.");
      }
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "The evidence search could not be completed.");
      latestResult = data;
      renderResults(data);
    } catch (error) {
      resultsSection.hidden = true;
      const message = error instanceof TypeError
        ? "Could not connect to the review service. Check your connection and try again."
        : error.message || "Unable to connect to the review service.";
      showError(message);
    } finally {
      setLoading(false);
    }
  }

  function safeLink(rawUrl) {
    try {
      const url = new URL(rawUrl);
      return url.protocol === "https:" || url.protocol === "http:" ? url.href : "";
    } catch (_) { return ""; }
  }

  function prettyDate(value) {
    if (!value) return "";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    return new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(date);
  }

  function makeArticle(article) {
    const card = document.createElement("article");
    card.className = "article-card";
    const top = document.createElement("div");
    top.className = "article-top";
    const source = document.createElement("span");
    source.className = "article-source";
    source.textContent = article.source || "News publisher";
    const match = document.createElement("span");
    match.className = "article-match";
    const score = Number(article.match_score) || 0;
    match.classList.toggle("strong", score >= 52);
    match.classList.toggle("some", score >= 24 && score < 52);
    match.textContent = article.match_label || "Topic match";
    top.append(source, match);

    const title = document.createElement("a");
    title.className = "article-title";
    title.textContent = article.title || "Open related article";
    const href = safeLink(article.url || "");
    if (href) {
      title.href = href;
      title.target = "_blank";
      title.rel = "noopener noreferrer";
    }
    const description = document.createElement("p");
    description.className = "article-description";
    description.textContent = article.description || "No summary was supplied for this article.";
    const meta = document.createElement("div");
    meta.className = "article-meta";
    const date = prettyDate(article.published_at);
    if (date) meta.append(document.createTextNode("Published " + date));
    if (article.fact_check_coverage) {
      const factCheck = document.createElement("span");
      factCheck.textContent = "Fact-check wording";
      meta.append(factCheck);
    }
    card.append(top, title, description, meta);
    return card;
  }

  function makeFactCheck(review) {
    const card = document.createElement("article");
    card.className = "fact-check-item";
    const title = document.createElement("a");
    title.textContent = review.title || "Open published review";
    const href = safeLink(review.url || "");
    if (href) {
      title.href = href;
      title.target = "_blank";
      title.rel = "noopener noreferrer";
    }
    const meta = document.createElement("div");
    meta.className = "fact-check-meta";
    const publisher = document.createElement("span");
    publisher.textContent = review.publisher || "Fact-check publisher";
    const rating = document.createElement("span");
    rating.textContent = "Publisher rating: " + (review.rating || "not supplied");
    meta.append(publisher, rating);
    const reviewDate = prettyDate(review.review_date);
    if (reviewDate) {
      const date = document.createElement("span");
      date.textContent = reviewDate;
      meta.append(date);
    }
    const claim = document.createElement("p");
    claim.className = "fact-check-claim";
    claim.textContent = "Reviewed claim: " + (review.claim_text || "Claim text unavailable.");
    card.append(title, meta, claim);
    return card;
  }

  function addTermChip(container, text) {
    const chip = document.createElement("span");
    chip.className = "term-chip";
    chip.textContent = text;
    container.appendChild(chip);
  }

  function renderResults(data) {
    const coverage = data.coverage || {};
    const articles = Array.isArray(data.articles) ? data.articles : [];
    const factChecks = data.fact_checks || { configured: false, available: false, reviews: [] };
    const reviews = Array.isArray(factChecks.reviews) ? factChecks.reviews : [];
    const newsSearchAvailable = data.news_search_available !== false;
    document.getElementById("resultStatus").textContent = newsSearchAvailable ? "Complete" : "NLP-only";
    const estimate = data.classifier_estimate;
    const assessmentCard = document.getElementById("assessmentCard");
    const verdictText = document.getElementById("verdictText");
    const verdictIcon = document.getElementById("verdictIcon");
    const verdictPill = document.getElementById("verdictPill");
    const estimateLabels = {
      likely_real: { title: "Likely real", icon: "M5 12.5 9.2 17 19 7", pill: "Text model estimate" },
      likely_fake: { title: "Likely fake", icon: "M6 6 18 18M18 6 6 18", pill: "Text model estimate" }
    };
    const selectedEstimate = estimateLabels[estimate];
    assessmentCard.dataset.verdict = selectedEstimate ? estimate : "inconclusive";
    verdictText.textContent = selectedEstimate ? selectedEstimate.title : "Inconclusive";
    verdictIcon.setAttribute("d", selectedEstimate ? selectedEstimate.icon : "M12 3 3.7 18a1.6 1.6 0 0 0 1.4 2.4h13.8a1.6 1.6 0 0 0 1.4-2.4L12 3zM12 9v4M12 16.5h.01");
    document.getElementById("verdictEyebrow").textContent = selectedEstimate ? "TEXT MODEL ESTIMATE" : "EVIDENCE REVIEW";
    verdictPill.textContent = selectedEstimate ? selectedEstimate.pill : "Human review needed";
    const evidenceSummary = data.evidence_summary || "Review the sources below before drawing a conclusion.";
    document.getElementById("evidenceSummary").textContent = selectedEstimate
      ? "A wording-based model estimates this claim is " + (estimate === "likely_real" ? "likely real. " : "likely fake. ") + "This is not a confirmed fact-check. " + evidenceSummary
      : evidenceSummary;
    document.getElementById("totalMatches").textContent = newsSearchAvailable ? (Number(data.total_results) || 0).toLocaleString() : "Unavailable";
    document.getElementById("publisherCount").textContent = String(Number(coverage.publisher_count) || 0);
    document.getElementById("recentCoverage").textContent = String(Number(coverage.recent_count) || 0);
    document.getElementById("factCheckWording").textContent = String(Number(coverage.fact_check_wording_count) || 0);

    const terms = document.getElementById("searchTerms");
    terms.replaceChildren();
    (Array.isArray(data.search_terms) ? data.search_terms : []).forEach(function (term) { addTermChip(terms, term); });
    if (data.search_query) {
      const queryNote = document.createElement("small");
      queryNote.className = "query-note";
      queryNote.textContent = "Search strategy: " + data.search_query;
      terms.appendChild(queryNote);
    }

    const factCheckStatus = document.getElementById("factCheckStatus");
    const factCheckList = document.getElementById("factCheckList");
    factCheckList.replaceChildren();
    if (!factChecks.configured) {
      factCheckStatus.textContent = "Optional source not configured";
      const note = document.createElement("p");
      note.className = "method-empty";
      note.textContent = "Add FACTCHECK_API_KEY to the server environment to search published ClaimReview articles. The news search still works without it.";
      factCheckList.appendChild(note);
    } else if (!factChecks.available) {
      factCheckStatus.textContent = "Lookup unavailable";
      const note = document.createElement("p");
      note.className = "method-empty";
      note.textContent = "The published fact-check service could not be reached. News coverage is still shown below.";
      factCheckList.appendChild(note);
    } else if (!reviews.length) {
      factCheckStatus.textContent = "No close reviews found";
      const note = document.createElement("p");
      note.className = "method-empty";
      note.textContent = "No closely related published review was found. That does not prove the claim either way.";
      factCheckList.appendChild(note);
    } else {
      factCheckStatus.textContent = reviews.length + " possible review" + (reviews.length === 1 ? "" : "s");
      reviews.forEach(function (review) { factCheckList.appendChild(makeFactCheck(review)); });
    }

    document.getElementById("modelSignal").textContent = data.classifier_signal || "The optional text model is unavailable.";
    const list = document.getElementById("articleList");
    list.replaceChildren();
    if (articles.length) articles.forEach(function (article) { list.appendChild(makeArticle(article)); });
    else {
      const empty = document.createElement("p");
      empty.className = "empty-results";
      empty.textContent = newsSearchAvailable
        ? "No matching articles came back for this search. Try fewer words, a person or place name, or the original headline."
        : "News search is temporarily unavailable. The estimate above uses text patterns only; article evidence could not be retrieved.";
      list.appendChild(empty);
    }
    document.getElementById("showingCount").textContent = articles.length
      ? "Showing " + articles.length + " of " + (Number(data.total_results) || articles.length)
      : newsSearchAvailable ? "No articles" : "Source search unavailable";
    const ocrDetails = document.getElementById("ocrDetails");
    const ocrText = document.getElementById("ocrText");
    ocrText.textContent = data.ocr_text || "";
    ocrDetails.hidden = !data.ocr_text;
  }

  async function copySummary() {
    if (!latestResult) return;
    const facts = (latestResult.fact_checks && latestResult.fact_checks.reviews) || [];
    const ratings = facts.map(function (item) {
      return "- " + item.publisher + ": " + item.rating + " — " + item.url;
    }).join("\n");
    const summary = [
      "News evidence review",
      "Input: " + latestQuery,
      "Assessment: " + (latestResult.classifier_estimate === "likely_real" ? "Likely real (text model estimate)" : latestResult.classifier_estimate === "likely_fake" ? "Likely fake (text model estimate)" : "Inconclusive"),
      latestResult.evidence_summary || "",
      ratings ? "Published fact-check reviews:\n" + ratings : ""
    ].filter(Boolean).join("\n");
    try {
      await navigator.clipboard.writeText(summary);
      showToast("Review summary copied.");
    } catch (_) {
      showToast("Clipboard access is unavailable in this browser.");
    }
  }
})();
