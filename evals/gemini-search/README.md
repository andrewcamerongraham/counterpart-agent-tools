<!-- SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors -->
<!-- SPDX-License-Identifier: MPL-2.0 -->

# Gemini search eval

This is a live tier-3 check, like the tier-2 release smoke in `CONTRIBUTING.md`.
It needs network, a real Gemini API key and money. The offline test suite never
runs it.

## Run it

```sh
python -m counterpart_gemini_search.evaluate \
  --questions evals/gemini-search/questions.json \
  --prices evals/gemini-search/prices.json \
  --reports evals/gemini-search/reports/
```

Optional values:

- `--model` selects the answer model. The default is the tool's default model.
- `--judge-model` selects the judge model. The default is `gemini-4-carbon`.
- `--timeout` is the time limit in seconds for one request. The default is 180.

The runner writes one report, `DIR/<UTC time as YYYY-MM-DDTHHMMSSZ>.md`, and
exits 0 whatever the pass rate. Reports go in
`evals/gemini-search/reports/`. No live report is committed; the first live run
is a separate operator step.

## What it checks

For each question the runner makes one grounded search and checks three
properties:

1. **searched**: the reply has at least one `webSearchQueries` entry.
2. **cited**: the reply has at least one `groundingSupports` claim, and each
   claim has at least one `groundingChunkIndices` value that names an existing
   chunk.
3. **supported**: for each claim, at least one cited page supports the claim's
   `segment.text`. The runner resolves the cited URL through the redirect
   resolution, fetches it under the page-fetch limits, extracts its text, and
   asks the judge model for a JSON object `{"supported": true}` or
   `{"supported": false}`.

A question passes when all three properties hold. The report shows the pass
rate and an estimated cost. The estimate adds the token cost of each request and
the search-query price for each `webSearchQueries` entry. It ignores the free
monthly search allowance, so it is an upper bound.

## Prices

The operator updates `prices.json` with a new `date` when prices change. The
current values were read from the paid-tier table at
`https://ai.google.dev/gemini-api/docs/pricing` on 2026-12-06. That page says the
`gemini-3.8-flash` prices double on 2027-01-01.

## Limits

Property 2 checks only the claims that grounding supports name. Answer text that
lies outside every grounding support is not checked.

The page fetch refuses `http` URLs, except when `GEMINI_ENDPOINT` is a loopback
`http` URL, where it accepts exactly that host and port. It refuses `https` URLs
whose host is `localhost`, or an IP literal (including a numeric form that
`socket.inet_aton` accepts) unless the address is global and is not multicast,
reserved, or, for IPv6, site-local. That rule refuses the shared address space
`100.64.0.0/10`, multicast, the deprecated site-local range `fec0::/10`, and the
NAT64 range `64:ff9b::/96`, even when the embedded IPv4 address is public. Host
names that resolve by DNS to internal addresses are outside this check. Run the
eval in an environment where that DNS limit is acceptable.
