# Hamsa Reviews

Look up a local business and read what its genuine reviews warn about, what rating they support, and what to ask before you commit. It is for anyone choosing a dentist, a car dealer or a hotel from hundreds of near-identical 5-star reviews.

Live site: https://reviews.pragnyalabs.com. It still runs the first version; the one described here replaces it at the next release.

| The brief | The evidence behind it | On a phone |
|---|---|---|
| ![Brief for a car dealer: Proceed with precautions, 3.7 stars, with recent complaints and questions to ask](docs/screenshots/brief.jpg) | ![Evidence tab with reviews per week, stars before and after filtering, and how 4.6 becomes 3.7](docs/screenshots/evidence.jpg) | ![The same brief on a phone](docs/screenshots/brief-phone.jpg) |

| Find a business | See the price first |
|---|---|
| ![Home page with the search box and briefs that are free to read](docs/screenshots/home.jpg) | ![Setup page with the sites to read, the models to use and the price](docs/screenshots/setup.jpg) |

The car dealer brief comes from real reviews collected in November 2026. The other businesses on the home and setup screens are test data.

## The problem

A 4.6 rating can hide a bad year. Staff ask happy customers for a review at the counter, some reviews are written by AI, and many say only "great service". The review that mentions the surprise fee is on page nine.

Hamsa is the swan in Indian myth that can drink the milk out of milk mixed with water.

## How it works

```mermaid
flowchart LR
    A[Name or link] --> B[Google Maps, Yelp, Reddit,<br>and Tripadvisor or Trustpilot]
    B --> C[Newest reviews<br>plus the lowest-rated ones]
    C --> D[Facts from dates, photos<br>and reviewer histories]
    D --> E[Small model labels<br>each review]
    E -->|genuine reviews| F[Large model<br>writes the brief]
    E -->|filtered out, still readable| G[Evidence]
    F --> H[Brief]
    F --> G
```

Models decide which reviews are genuine. There are no keyword lists or hand-set rules for that; the code collects facts, does the averages and passes them on. In a test on 157 hand-labelled reviews, the default small model told genuine from not genuine correctly 91% of the time ([method and results](docs/phase1_experiments.md)). Its label is an opinion about a review and proves nothing about the person who wrote it.

## What you get

- A verdict in plain words, with a rating worked out from the genuine reviews next to the listed one.
- Problems from the last 6 months first. Older ones that keep coming back are listed separately.
- Three to six questions to ask the business, each tied to the complaints that prompted it.
- Caveats found inside 4-star and 5-star reviews, and photos from genuine visits.
- A link from each claim to the reviews behind it.
- An Evidence tab with every review, the reason for its label, the charts and the reviewers' other Google reviews.
- A version of the brief rewritten for your purpose, such as buying a used car.

Finished briefs are free to read and share. A new one runs on your own API keys, and the page shows the price before you start. With the default models, 500 reviews cost about $0.22.

| Job | Default | You can also pick |
|---|---|---|
| Label each review | Jev 1.16 | Gemini, with review photos if you want |
| Check long reviews for AI writing | Off | Pangram 4.2 |
| Write the brief | Grok 4.7 | Gemini, OpenAI or Claude |

## Quick start

You need [uv](https://docs.astral.sh/uv/) and [pnpm](https://pnpm.io/). This runs the whole app over made-up review sites and models, so it needs no keys and costs nothing:

```bash
cd frontend && pnpm install && pnpm build
cd ../backend && uv run uvicorn tests.fake_app:app --port 18040
```

Open http://127.0.0.1:18040, search for "hotel", and type anything as the API keys.

To read real reviews, put `TREG_TOKEN` (a [treg](https://treg.to) token, which pays for the review fetches) and `GOOGLE_PLACES_API_KEY` in `.env` at the top of the repo, then start the real server from `backend/`:

```bash
uv run uvicorn hamsa_backend.app:app --port 8041
```

| Optional setting | What it does | Default |
|---|---|---|
| `TREG_DAILY_CALL_CAP` | Most review-site calls the server pays for in a day | 6000 |
| `PLACES_DAILY_CALL_CAP` | Most Google Places calls in a day | 3000 |
| `HAMSA_DATA_DIR` | Folder for the database and photo copies | `data/` |

Run the tests with `uv run pytest` in `backend/` and `pnpm test` in `frontend/`. Neither uses the network. `./deploy.sh` builds and deploys to the project's own server, `./deploy/cutover.sh` is the one-time switch from the first version (`deploy.sh` refuses to run before it), and `./deploy/set-token.sh` stores the treg token there.

## Your keys and data

Your API keys stay in the server's memory for one run. They are not written to disk or logged, and the browser does not save them. Review text goes to the model providers you pick, under your keys.

The server keeps finished briefs, the public reviews behind them and copies of their photos. Fetched reviews are reused for 7 days. A brief rewritten for your purpose is not listed on the home page. Anyone with its link can open it until 3 hours after the run.

## Known gaps

- A run reads at most 1,500 reviews, so a business with more gets its newest and its lowest-rated ones.
- Only Google shows a reviewer's other reviews.
- Trustpilot reviews cover a whole company and cannot be narrowed to one branch.
- Tripadvisor and Trustpilot are added by the type of business, or when you paste their link.
- Grok does not cap its own reasoning, so a rare long answer can cost more than the estimated maximum.

## Credits

Reviews are fetched through [treg](https://treg.to), and business search uses the Google Places API. The interface is built with React, [shadcn/ui](https://ui.shadcn.com), [Base UI](https://base-ui.com) and Recharts, and set in [Libre Franklin](https://github.com/impallari/Libre-Franklin). There is no licence file yet, so no reuse rights are granted.
