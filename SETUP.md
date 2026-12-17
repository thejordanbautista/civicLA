# Setup: GitHub + Mapbox (about 30 minutes, $0)

You need two free accounts. Everything else runs on its own once these steps are done.

---

## Part 1 — GitHub (code, daily updates, free hosting)

### 1. Make an account
Go to https://github.com/signup and create a free account. Your site lives at `https://thejordanbautista.github.io/civicLA/`.

### 2. Create the repository
1. Click **+** (top right) → **New repository**.
2. Repository name: `civicla`
3. Choose **Public** (required for free GitHub Pages and free Actions minutes; it's open source anyway).
4. Leave "Add a README", ".gitignore" and "license" **unchecked**.
5. Click **Create repository**.

### 3. Upload the code
**Already done.** Claude pushed the code to `thejordanbautista/civicLA`.

### 4. Let the daily job save its updates
Repo → **Settings** → **Actions** → **General** → scroll to **Workflow permissions** →
select **Read and write permissions** → **Save**.

### 5. Turn on the website
Repo → **Settings** → **Pages** → under **Build and deployment**, open the **Source** dropdown
(it says "Deploy from a branch") and choose **GitHub Actions**. Nothing else on that page needs
changing: no branch, no folder, no custom domain for now.

Do Part 2 now, then come back for step 6.

### 6. Add the Mapbox token
Repo → **Settings** → **Secrets and variables** → **Actions** → **Variables** tab →
**New repository variable**.
- Name: `MAPBOX_TOKEN`
- Value: your `pk.…` token from Part 2
- **Add variable**

It's a *variable*, not a secret, on purpose: Mapbox public tokens are meant to be visible in
web pages. The URL restriction in Part 2 is what keeps others from using it.

### 7. Run it once
Repo → **Actions** tab. If asked, click **I understand my workflows, go ahead and enable them**.
Click **Daily update** → **Run workflow** → **Run workflow**.
Wait about 2 minutes for both jobs to turn green, then open
`https://thejordanbautista.github.io/civicLA/`.

From now on it runs every morning around 5:15 a.m. Pacific, and again whenever code changes.

---

## Part 2 — Mapbox (the map)

### 1. Make an account
Go to https://account.mapbox.com/auth/signup/.

**Choose carefully:**
- **Start without a credit card** gives a trial limit of **5,000 map loads a month**. Fine for
  building and the soft launch. If you go over, the map stops loading; nothing is billed.
- **Adding a card** unlocks the regular free tier of **50,000 map loads a month**. Usage
  beyond that is billed (about $5 per 1,000 loads). You can start without a card and add one
  before public launch.

A "map load" is one visit that opens the map. Panning and zooming are free.

### 2. Create a token for the site
1. Go to https://account.mapbox.com/access-tokens/ → **Create a token**.
2. Name: `civicla-web`
3. Scopes: leave the **public** scopes as they are. Don't tick any secret scopes.
4. **URL restrictions** — add both:
   - `https://thejordanbautista.github.io` (your domain; covers every path, so capital letters in `civicLA` can't trip it)
   - `http://localhost:8000` (for testing on your computer)
5. **Create token**. Copy the token that starts with `pk.`

Go back to GitHub Part 1, step 6.

### 3. Keep an eye on cost (if you add a card)
https://account.mapbox.com → **Statistics** shows map loads per month. Check it after launch.
If traffic grows past the free tier, the cheapest options are: show the list first and load the
map only when someone taps "Show map", or switch to a free map library (MapLibre) with free tiles.

---

## Part 3 — Let Claude do the rest

Once Parts 1 and 2 are done, connect GitHub to Claude so it can work in the repo directly:

1. In Claude, open **Settings → Connectors** and connect **GitHub** (it installs the Claude
   GitHub app). When GitHub asks which repositories, choose **Only select repositories** →
   `civicla`.
2. In this chat, say: "The repo is thejordanbautista/civicLA. Take it from here."

See the README section "What Claude can and can't do" for the split of work.

---

## Test on your own computer (optional)
```bash
pip install -r requirements.txt
python -m pytest -q
python scripts/update.py && python scripts/build.py
# put your pk. token in site/config.js (don't commit it), then:
python -m http.server -d site 8000
# open http://localhost:8000
```
