# Stock Analysis Dashboard

A stock-market dashboard that runs on your own computer. It brings live prices, news from several sources within seconds, insider trades and a detailed page for every stock into one place, with a crypto view for Bitcoin, Ether and Solana. Behind it is a research project that tested dozens of trading ideas on 10–26 years of market data. Only one rule survived: the **weak-close bounce on QQQ**, described below with its full record.

It uses free data: an [Alpaca](https://alpaca.markets) account for prices and news, plus public data from Yahoo Finance, Nasdaq, OpenInsider and the SEC. It never places orders.

![Main page](docs/screenshots/main.png)

![Stock page](docs/screenshots/stock.png)

> For information and education, not investment advice. A buy/sell signal appears only where a rule passed historical testing; everything else is shown as context. Hover any heading on the dashboard for what it means.

## Contents

- [Highlights](#highlights)
- [The QQQ weak-close bounce: the one rule that passed](#the-qqq-weak-close-bounce-the-one-rule-that-passed)
- [What else was tested](#what-else-was-tested)
- [The main page, card by card](#the-main-page-card-by-card)
- [The stock page, card by card](#the-stock-page-card-by-card)
- [The crypto view](#the-crypto-view)
- [How it gets its data](#how-it-gets-its-data)
- [How it works inside](#how-it-works-inside)
- [What you need](#what-you-need)
- [Setup](#setup)
- [Run](#run)
- [Configuration](#configuration)
- [Troubleshooting](#troubleshooting)
- [Project layout](#project-layout)
- [Research results in data/odds](#research-results-in-dataodds)
- [Limitations](#limitations)
- [Disclaimer](#disclaimer)
- [License](#license)

## Highlights

- **Live prices:** updated every 2 seconds while stocks trade, day and night. Each price is the newest trade among Yahoo Finance's stream (every symbol on screen, a few seconds late), IEX in real time (up to 30 symbols) and, about 15 minutes late, every US exchange and the overnight session. The page says which you're seeing.
- **News in seconds** from Alpaca's live stream, Yahoo Finance, Nasdaq.com and Canadian press releases. Repeats are removed, and every story is tagged and given a positive or negative tone.
- **A stock page modelled on a broker's:**
  - a chart with intervals, pre/after-hours bars, moving averages, volume and lines you draw;
  - market details and financials;
  - Wall Street's targets and estimates, with each estimate's period;
  - every big holder.
- **Crypto view:** a Stocks / Crypto switch at the top of the main page. Bitcoin, Ether and Solana with live prices around the clock, a page for each coin (chart, order book, key numbers, headlines), coins in search and the watchlist, and a Crypto filter in the live news. For watching: no buy/sell signal.
- **Insider trades:** every Form 4 buy and sale, by stock or filing by filing, with cluster, CEO/CFO and size filters.
- **Honest signals:** only rules that passed historical testing give a buy/sell signal. EMA, RSI, MACD and VWAP failed testing and were taken off the chart; the 50- and 200-day averages stay as reading tools, with their test results in their tooltips.
- **Fast:**
  - pages draw from saved copies at once, then refresh;
  - the server warms up your watchlist's pages in the background;
  - a priority queue keeps the page you're looking at first in line.
- **Dark and light themes** that follow you across pages and tabs, a hover explanation on every heading, and what each company, coin or index is when you hover its ticker.

## The QQQ weak-close bounce: the one rule that passed

![QQQ bounce rule on the dashboard](docs/screenshots/qqq-signal.png)

### The rule

- **Buy** QQQ at the close on a day it closes in the **bottom 20% of its day's range**: (close − low) ÷ (high − low) below 0.2.
- **Sell** at the first later close **above the previous day's high**.
- Nothing else: no stop-loss, no profit target, one position at a time. Trades last about 3–4 days, and the money sits in cash about 6 days in 10.

In plain words: the Nasdaq-100 tends to bounce back after a day that closes near its low, and the rule holds only until the bounce shows.

The 12 published rules tested on SPY and QQQ covered same-day, overnight, swing and hourly trading, with the pass mark set in advance. This was the only one that passed on both funds. Pass mark: the average trade positive after costs in 2000–2015, 2016–2020 and 2021–2026, and a t-statistic of at least 3.0 for 2016–2026.

### Results, 2000 to 2026

QQQ daily prices from Yahoo Finance, adjusted for splits (QQQ split 2-for-1 in March 2000) and dividends. Cost: 0.01% on each buy and each sell. Money earns nothing while out of the market. Prices shown are the adjusted closes on the first and last day of each period.

| Period | QQQ start → end | Trades | Winners | Avg trade | Rule a year | Rule's worst drop | Holding a year | Holding's worst drop | $10,000 became (rule / holding) |
|---|---|---|---|---|---|---|---|---|---|
| 2000-01-03 → 2026-11-27 | $79.76 → $650.99 | 724 | 72% | +0.55% | **+14.6%** | 46% | +8.1% | 83% | **$390,480** / $81,622 |
| 2000 → 2015 | $79.76 → $103.69 | 437 | 70% | +0.50% | **+13.2%** | 46% | +1.7% | 83% | $72,461 / $13,000 |
| 2016 → 2020 | $101.50 → $303.43 | 121 | 78% | +0.84% | +21.7% | 22% | +24.5% | 29% | $26,638 / $29,894 |
| 2021 → 2026-11-27 | $299.14 → $650.99 | 166 | 72% | +0.50% | +14.2% | 18% | +14.1% | 35% | $21,850 / $21,762 |
| **2016 → 2026-11-27** | $101.50 → $650.99 | 287 | 74% | +0.64% | **+17.5%** | **22%** | +18.6% | 35% | $58,205 / $64,137 |

**What the table says:**
- Over the whole period the rule left buy-and-hold far behind, because it sat out most of the 2000–2002 and 2008 crashes. QQQ itself took until 2015 to recover its 2000 price.
- **Since 2016,** in a strong bull market, the rule made slightly less than holding QQQ: 17.5% a year against 18.6%. But it did so with a much smaller worst drop (22% against 35%), a better return for the risk (Sharpe ratio 1.07 against 0.87), and only 38% of days in the market.
- The average trade over 2016–2026 was +0.64%: on $10,000, about +$64 a trade before taxes. 74% of trades won. The worst trade lost 8.8% and the best gained 8.7%.

The dashboard's own replay, on Alpaca's consolidated-tape prices from 2016-01-04 to 2026-12-01, agrees: 287 trades, 74% winners, +0.63% a trade, 17.1% a year with a 22% worst drop, against 18.9% and 35% for holding QQQ.

### Year by year since 2016

| Year | Trades | Winners | Rule | Holding QQQ |
|---|---|---|---|---|
| 2016 | 25 | 84% | +22.7% | +9.4% |
| 2017 | 17 | 82% | +12.6% | +31.5% |
| 2018 | 21 | 57% | −10.5% | −1.8% |
| 2019 | 24 | 75% | +11.7% | +38.4% |
| 2020 | 32 | 84% | +89.1% | +46.0% |
| 2021 | 29 | 86% | +27.0% | +29.2% |
| 2022 | 36 | 64% | **+6.1%** | **−33.2%** |
| 2023 | 29 | 76% | +23.5% | +55.9% |
| 2024 | 28 | 68% | +15.0% | +27.7% |
| 2025 | 19 | 74% | +8.4% | +21.0% |
| 2026 (to Nov 27) | 22 | 64% | +6.2% | +6.5% |

Each year is measured on its own, from its first close to its last, in both columns, and a trade still open at the year's end is left out. So the holding figures differ a little from published calendar-year returns, which start from the previous year's close.

The pattern: it makes most of its edge in sharp sell-offs and rebounds, like 2020 and 2022, and lags in smooth rallies, like 2017, 2019 and 2023, when QQQ rarely closes near its low.

### The latest trades

From the dashboard's replay (Alpaca prices, the same ones its signal card shows):

| Bought (close) | Sold (close) | QQQ prices | Result |
|---|---|---|---|
| Wed, Sep 30, 2026 | Fri, Oct 2 | $739.77 → $749.58 | +1.3% |
| Tue, Oct 6 | Wed, Oct 21 | $759.66 → $725.20 | −4.6% |
| Thu, Oct 22 | Mon, Oct 26 | $704.47 → $712.20 | +1.1% |
| Mon, Nov 2 | Wed, Nov 4 | $681.09 → $691.95 | +1.6% |
| Thu, Nov 5 | Mon, Nov 9 | $647.05 → $679.35 | +5.0% |
| Mon, Nov 16 | Mon, Nov 23 | $661.75 → $651.03 | −1.7% |

### On other funds

- **SPY:** passed. Results:
  - 2016–2026: 292 trades, 73% winners, +0.46% a trade, 12.5% a year with an 18% worst drop, against 14.3% and 34% for holding SPY.
  - 2000–2026: 11.3% a year against 8.0%, and $10,000 became $180,136 against $80,117.
- **Also passed** (2000–2026, on both Yahoo and Alpaca prices): **DIA, EFA, EWZ, XLK, XLP**.
- **Did not pass:**
  - IWM, MDY, EWC, EWJ, EWG and the other seven sector funds;
  - EEM and EWU (they passed on Yahoo prices only);
  - all 10 Canadian-listed funds tested (XIU, XIC, ZEB, XFN, XEG, XMA, XIT, XRE, XUT, XGD).
- **Single stocks:** the rule fails. On Tesla it made −9.4% a year since 2016. On the S&P 500's members of the time, it did worse than trading QQQ alone (18.8% a year with a 37% drop, against 17.8% and 22%, with 10 times the trades).

### With leverage

The same QQQ signals traded in **QLD**, a fund that moves twice QQQ's daily change, made **+29.2% a year from 2014 to 2026, with a 41% worst drop**: $10,000 became $273,076. That was the best of the QQQ strategies compared, options included. Leverage doubles the swings as well as the gains: a −10% day in QQQ is about −20% in QLD. In 2001–2013 the same approach made +18.5% a year but had a 67% worst drop. Before QLD's June 2006 launch, it's simulated as twice QQQ's daily move.

### How sure is it?

- **A stricter check** (December 2026) measured each trade against random timing, subtracting what QQQ earned on average over the same number of days. The rule's edge was positive in every period, on all 8 funds tested. But it was smaller: QQQ's t-statistic was 2.6 instead of 4.9, and SPY's 2.4 instead of 4.5, below the original pass mark of 3. About half of the average trade is simply the market's rise.
- **Timing:** it needs buying near the close. Buying at the next morning's open instead cut the results by about a quarter. Placing the order by hand at 3:30 pm instead of exactly at the close made no real difference over two years.
- **No stop-loss:** single trades can lose 8–9% (2016–2026) or 22% (2000–2015). It's a short swing trade, not a same-day trade.
- **Past results don't guarantee future ones.**

On the dashboard, QQQ, SPY, DIA, EFA, EWZ, XLK and XLP show this rule live on their stock pages. The card shows where the fund sits in today's range, the price line for a buy at 3:55 pm, the exit price while in a trade, and the latest trades.

## What else was tested

Every test included trading costs. Rules and pass marks were fixed before looking at results, and stock tests used the companies of the time, delisted ones included. None of these passed:

| Idea | Data | Result |
|---|---|---|
| Chart indicators as buy/sell rules: RSI 14, MACD, EMA 9/21, price above EMA 21, VWAP | 8 index funds 2000–2026; every liquid US stock 2016–2026; 5-minute bars 2016–2026 | 0 of 58. Every fund rule made less a year than holding since 2016 (QQQ: 9–12% against 18.4%). Day-trading versions all lost after costs. |
| 12 published price and volume indicators: momentum, pullbacks, 52-week highs, low volatility, unusual volume, "lottery" stocks | ~1,350 liquid US stocks a month, 2017–2026 | 0 of 12. The best (momentum) did +0.94% a month in 2017–20 and −0.17% in 2021–26. |
| Insider buying: any buy, $100K+, CEO/CFO, 3+ insiders | 150,305 purchases, 2016–2026 | 0 of 32. A month after a buy: +0.12% against similar stocks before costs. |
| Activist and 5%+ stakes (Schedule 13D) | 13,529 filings, 2016–2026 | 0 of 12. The move happens on the filing day; after that, targets lagged. |
| BlackRock's quarterly holdings (13F) | 2017–2026 | 0 of 4. Its changes follow index-fund money. |
| Earnings: run-ups, reactions, beats | 52,634 reports, 2016–2026 | 0 of 6. Companies beat 71% of the time, so a beat is already expected. |
| A stock's own earnings record and trend | 51,783 reports | 0 of 3 |
| Company fundamentals: value, profitability, buybacks, share issuance | SEC filings, 2017–2026 | 0 of 17 |
| Short interest | FINRA, 214 reports, 2017–2026 | 0 of 8 |
| The dashboard's news "lean" score | 2017–2026, and headlines May–Nov 2026 | No edge. It describes the news; it doesn't forecast. |
| Trend-following and sector/country rotation across US and Canadian funds | 2000–2026 | 0 of 4. Smaller drops but less growth. |
| Day trading: opening-range breakouts, VWAP reclaim, gap rules, leveraged funds with quick profit targets | 1- and 5-minute data, 2016–2026 | Lost money after realistic slippage (109 of 112 leveraged-fund versions). |
| Options: buying calls and puts on schedules or on signals, selling covered calls and puts | Real option prices 2024–2026; synthetic 2001–2026 | Buying lost more often than it won (QQQ weekly calls: median trade −65%). Selling earned less than the shares. |
| Crypto: 4 hourly rules trading around the clock, dip-buying (the weak-close bounce, RSI 2) and daily trend rules (50-day average, momentum, breakout) | Bitcoin from 2014, Ether from 2017, Solana from 2020, at 0.1–1.0% a trade | Hourly rules lost in all 12 versions at 0.4% a trade. Dip-buying lost: crypto trends rather than bounces. Daily trend rules cut the deep drops (Bitcoin above its 50-day average: worst drop 61% against 83% for holding) but gave up booms, and passed the every-period test only 2 times in 9. |
| Copying last year's biggest winners | Every November, 2017–2026 | 12.2% a year against SPY's 14.4%, with a worst year of −51%. |
| AI price forecasts (Kronos) | 20 TSX stocks, 60 unseen weeks | No skill |

## The main page, card by card

| Card | What it shows | Refreshes |
|---|---|---|
| Ticker tape | Watchlist stocks and the day's biggest movers with their live price and change | live |
| Index tiles | SPY, QQQ, IWM and DIA with a mini chart of the window chosen at the top | live prices; charts on load |
| Watchlist | Live price, change over the last 24 hours (pre-market, after-hours and overnight trades count), change over the window (1D, 7D, 30D, 90D, 1Y), expected move from option prices, the lean score and the latest headline. Add a stock in the box; remove it with ×. | live prices; lists every 8 min |
| Live news | Every headline within seconds, filtered to Top stocks (S&P 100, Nasdaq-100, TSX 60, your watchlist and the day's movers), US, Canada, Crypto, Watchlist or All. Each item shows its tickers' moves today. | every 3 s |
| Top gainers / losers | The biggest movers over the window among all US-listed companies trading $50M+ a day ($5+, funds left out; about 1,500 are followed), with their expected move and dollar volume | every 8 min |
| Headlines | All headlines for the watchlist and the day's movers, filtered by category (deal, analyst, results…) and tone. Switch between all stocks and your watchlist only, or type a ticker in the filter box for one stock. | every 8 min |
| Earnings calendar | Who reports in the coming days, with the move option prices imply up to the first expiry after the report | daily |
| Leaning up / down | The stocks with the most positive and most negative headlines and analyst calls over the window (from −4 to +4) | every 8 min |
| Insider trades | Every insider buy and sale filed in the window (SEC Form 4): by stock (amounts added up, who traded, average buy price, the move since) or each filing. Filters: 3+ insiders, CEO or CFO, officers and directors, $1M+, your watchlist. | 30 min (2 h for 90D and 1Y) |

**Insider trades** over the last 7 days, grouped by stock, largest first:

![Insider trades card](docs/screenshots/insiders.png)

## The stock page, card by card

| Card | What it shows |
|---|---|
| Header | Price (live), change over 24 hours and over the window, session (pre-market, open, after hours), a one-line description of the company with sector, headquarters, staff and website, and an add/remove watchlist button. When you scroll down, the top bar keeps the symbol, live price, change and session in view; click it to go back up. |
| Price history | Candlesticks from 1 day to 5 years. **Intervals:** 1/5/15 minutes on 1D, 15/30/60 minutes on 5D. **Extended hours:** overnight (8 pm – 4 am ET), pre-market and after hours, drawn lighter; each intraday day runs 8 pm to 8 pm, as the exchanges count it from 6 Dec 2026. Overnight bars come from Blue Ocean (an overnight venue), and from all exchanges once Alpaca's full-market bars carry the overnight session. **Indicators:** 50/200-day averages, volume and a current-price line. **Drawing:** price lines and trend lines, kept per stock in your browser. The last candle moves with the live price. |
| Watchlist | Your watchlist with live prices, beside the chart |
| Market details | **Market:** open, live IEX bid/ask/last sale with sizes, high, low, volume, average volume, previous close, 52-week high/low, exchange. **Financials:** market cap and P/E at today's price, forward P/E, EPS, dividend yield, beta, revenue, profit margin. Funds show family, assets, expense ratio and yield instead. **Earnings chart:** the last 8 reports' EPS against estimates (beats green, misses red, the next estimate hollow), or quarterly revenue. A quarter that came mostly before the stock listed is marked "before listing" and not compared: the company then had far fewer shares (Kailera's first 2026 quarter: a loss of $3,650 a share on 21,607 shares). The profit margin is worked out from the last four quarters when Yahoo gives none. |
| Tiles | Change over 1D, 1W, 1M, 3M, YTD and 1Y; 52-week range; 50/200-day averages; dollar volume; expected move; implied volatility; next earnings date |
| Buy/sell signal | Only on funds where a tested rule applies (see above) |
| Wall Street analysts | Average, median, high and low 12-month targets, ratings, earnings and revenue estimates (with each period's end month and the next report date), each firm's latest call, how past targets on this stock turned out a year later, and the company's own guidance from its headlines |
| Before and after earnings | Every past report day by day (7 days before, the reaction, 7 days after), beats against misses, and what the all-company study found |
| Lean, expected move by expiry | The news score, split into headline tone and analyst calls, with every headline that counted (+1 or −1) and a link to it; the move option prices imply about 1 week, 1 month and 3 months out |
| Insider trades | Two years of Form 4 filings of every kind (buys, sales, option exercises, grants, gifts, tax withholding), following the window at the top (the latest 25 when it has none) or all at once; sortable |
| Big holders | Every institution in the latest quarter's 13F filings and every insider with a reported position or a Form 4 filing in the last 2 years, in one list: shares, % of the company, value at today's price, the quarter's change. Insiders show their latest trade with its price per share; the Insiders view adds the average price of their open-market buys and how today's price compares (hover for each purchase). Filters and search. |
| Headlines | This stock's headlines from all sources, filtered by category and tone |

**Market details and financials** (NVDA), with the last 8 reports against Wall Street's estimates:

![Market details card](docs/screenshots/details.png)

**Big holders:** every institution and insider in one list, with each one's change over the quarter:

![Big holders card](docs/screenshots/holders.png)

## The crypto view

The **Stocks / Crypto** switch at the top of the main page swaps the stock cards for three coins: Bitcoin (BTC), Ether (ETH) and Solana (SOL). The choice is remembered, and `/?mode=crypto` opens it directly. Coins trade every day, so windows are calendar days.

| Card | What it shows | Refreshes |
|---|---|---|
| Coin tiles | Each coin's live price and its change over the window, with a mini chart | live prices; charts every 2 min |
| Coins | Price, change over 24 hours and over the window, the window's range, the latest headline and a watchlist button | live prices; ranges every 2 min |
| Crypto headlines | The coins' headlines over the window, filtered by coin and tone | every 2 min |
| Live news | The stock view's card; its Crypto filter shows crypto stories as they arrive, with each coin's 24-hour change | every 3 s |

**A page for each coin** (`/crypto/BTC`, `/crypto/ETH`, `/crypto/SOL`):

| Card | What it shows |
|---|---|
| Header | Live price (every 2 seconds), change over 24 hours and over the window, tabs for the other coins, a watchlist button. The top bar keeps the price in view when you scroll down. |
| Price history | Candlesticks: 5-minute bars for 1 day, 30-minute for 5 days, hourly for a month, daily for 6 months and a year, weekly for 5 years. The last candle moves with the live price. |
| Order book | The best 12 bids and asks on Alpaca's crypto venue, with sizes, values, the spread and the midpoint, every 3 seconds |
| Key numbers | 24-hour range; change and range over the window; 52-week range; all-time high and how far below it the price is; 24-hour volume across the market and on Alpaca's venue |
| Headlines | The coin's headlines over the window, filtered by tone |

Coins can be added to the watchlist from search or the Coins card; they then show in the stock view's watchlist and ticker tape too, without an expected move or lean score (those come from options and stock news).

There is **no buy/sell signal** for coins: hourly trading rules and buying dips lost money after trading costs in this project's tests (see [What else was tested](#what-else-was-tested)).

![Coin page](docs/screenshots/crypto.png)

## How it gets its data

| What | Source | How |
|---|---|---|
| Live news (US) | Alpaca (written by fiscal.ai) | Each story is credited to the site it links to. Alpaca's news WebSocket pushes every headline within seconds. After a start or reconnect, Alpaca's news API fills the gap (its archive starts in late April 2026). |
| More news | Yahoo Finance, Nasdaq.com | yfinance's `get_news` (up to 100 stories a symbol) and Nasdaq's `articlebysymbol` API, for the watchlist, the day's movers and every stock page |
| Canadian news | Cision (newswire.ca) RSS | Every 30 seconds on weekdays 7 am – 7 pm ET (every 2 minutes otherwise), only while the page has been used in the last 10 minutes |
| Stock prices | Alpaca market data, Yahoo Finance's stream | Daily and intraday bars from the consolidated tape (SIP; about 15 minutes behind on the free plan). Real-time IEX trades over a WebSocket for up to 30 symbols on screen, snapshots for the rest. The latest 15 minutes of intraday charts come from real-time IEX bars. Each live price is also checked against the last trade on every US exchange (`delayed_sip`) and, in the evening and night, the overnight session (`overnight`), both ~15 minutes late, and against Yahoo Finance's WebSocket stream, a few seconds late; the newest trade wins. |
| Expected move | Alpaca | At-the-money option prices (the free indicative feed): what the options market prices in for each stock |
| Company facts, analysts, earnings dates, financials, insiders' holdings | Yahoo Finance (yfinance) | Cached for hours; company summaries are saved on disk for 30 days |
| Insider trades | OpenInsider (SEC Form 4) | The screener, for the chosen window. Values that look like data errors (bigger than 30 days of all trading) are flagged ⚠. |
| Institutional holders | Nasdaq (SEC 13F) | Every holder of the latest quarter, 1,000 per page |
| Crypto | Alpaca crypto data, Yahoo Finance | **Live price:** the midpoint of the best bid and ask on Alpaca's crypto venue, which updates every second (the venue trades only now and then, so its last trade can be minutes old). **Order book and charts up to a month:** Alpaca. **Daily history** (6-month to 5-year charts, windows of 30 days and more, 52-week range, all-time high, volume across the market): Yahoo Finance, which covers the whole market. Alpaca's own daily highs and lows can be far off it (Solana's high on 23 Nov 2026 was 14.9% above the market's), so the shorter charts' highs and lows are held to each finished day's market-wide range. **Headlines:** Yahoo Finance, read every few minutes (Alpaca's news has almost no crypto stories). |
| "Top stocks" news filter | Wikipedia | S&P 100, Nasdaq-100 and TSX 60 member lists, refreshed weekly |

**How headlines are processed:**
- **Merging:** Alpaca's, Yahoo's and Nasdaq's stories are merged, and repeats are removed by matching the headline text. Broken characters are fixed, and Nasdaq's relative times ("5 hours ago") become approximate times.
- **Tagging:** each headline gets a category: deal, legal, leadership, analyst, results, rules, other.
- **Which stocks a story is about:** sources tag stories loosely: Yahoo attaches every ticker an article mentions, so a "2 healthcare stocks" piece can arrive tagged Nvidia, and a Canadian release's TSX ticker can be a different US company. A tagged stock keeps a story only if the headline names it: its ticker, its company name or one of its best-known brands ("Google" for Alphabet). Funds, coins and market indexes keep their tags (`dashboard/relevance.py`).
- **Per stock:** a stock page shows only stories whose headline names that stock; Nasdaq's general-news fallback is turned off, so a thinly covered stock shows its own few stories rather than market news.
- **Tickers:** only US-listed stocks and funds become links. Market indexes that Yahoo tags (^GSPC, ^IXIC and others) show by name and open the fund that tracks them (SPY, QQQ, DIA, IWM); private companies (.PVT) and foreign listings are dropped, and so are crypto tags on stock headlines. In the crypto view and the live news, Bitcoin, Ether and Solana tags open their coin pages.
- **Topic and tone:** each headline is read for what happened (`dashboard/headlines.py`): an analyst's action, a price move, a court or regulator's decision, results, a deal, a contract, a change of leadership. It is marked good or bad for the company only when it reports a clear event. Questions, opinion pieces, routine announcements and law-firm adverts carry no tone, background ("despite a record quarter") is set aside, and a headline that names several companies is read for each one. On 120 headlines labelled by hand before looking at the answers, 96% of its good or bad marks were right (the word lists it replaced: 64%).
- **Prices** are the ones really traded, adjusted for splits but not for dividends, in the charts, changes, averages and 52-week ranges. Highs and lows of the last days are checked against 5-minute bars, which leaves out false prints.
- **The change over a day** counts from the last official close. From 8 pm New York time a trade belongs to the next trading day, so overnight and before the open it counts from the close just past.
- **Market cap** counts every share class. Money of companies that don't report in dollars is shown in their own currency.
- **Earnings dates** marked "est." are Yahoo's estimates; the others have been announced by the company.
- **Analysts' calls:** Yahoo's list of each firm's calls stopped on 2026-11-12 for every stock, while its averages, counts and estimates still move. Newer calls are read from headlines (`dashboard/calls.py`): the firm, the rating and the target before and after, with a link to the story. A story about several firms gives one call for each. Checked against Yahoo's list for October and November 2026, 131 of 133 targets and all 24 upgrades, downgrades and starts matched. Headlines have only about a quarter of all calls and half of the upgrades and downgrades, so the list is not complete.
- **Lean score:** the tone over the window (up to ±2) plus analyst upgrades, downgrades and price-target changes (up to ±2), from −4 to +4. The feed tags analyst headlines with the broker's ticker too, so those tickers are removed.

## How it works inside

- **Server:** a FastAPI app (`dashboard/server.py`) on 127.0.0.1:8765 serves the main page, the stock page and the coin page, and a JSON API. Static files are sent with `Cache-Control: no-cache`, and open pages reload themselves when the code changes (the live-price replies carry a version).
- **Request queue:**
  - Alpaca's free plan allows 200 requests a minute.
  - Every Alpaca request waits in a priority queue: the open page's main numbers and chart first, then its other cards in page order, then background work.
  - Background work is capped at 120 a minute and runs on separate workers.
- **Caches:**
  - Answers are kept in memory with time limits.
  - The main overview and insider lists are also saved to disk (`data/news/cache/`) and served at once while a fresh copy builds ("stale while revalidate").
  - Daily prices are saved once and topped up incrementally.
  - The browser keeps the last main page in its own storage, so a reload draws instantly.
- **Background:**
  - it rebuilds the main page's lists for every window when they're older than 8 minutes;
  - it prepares three watchlist stock pages a minute and refreshes the insider lists;
  - it pauses when nobody has used the page for 20 minutes, and the server stops after 6 hours without use.
- **Live prices in the browser:** prices update every 2 seconds while stocks trade, including overnight, every 20 seconds when the market is closed and every 30 seconds in a background tab. Polling stops after 2 hours hidden. Coin prices update every 2 seconds around the clock while the crypto view or a coin page is open.
- **Front end:** plain JavaScript and CSS, no build step. Charts use TradingView Lightweight Charts 4.2.0 (included); other charts are hand-drawn SVG. The fonts are IBM Plex Sans and Plex Mono. The colours are neutral greys with TradingView's up/down colours, checked for colour-blind readers and contrast.

### API

Every card has its own endpoint, so cards load independently:

| Endpoint | Returns |
|---|---|
| `GET /api/overview?days=N` | Main page lists: tiles, watchlist, movers, headlines, earnings, lean |
| `GET /api/quotes?symbols=&more=&focus=` | Live prices, the price 24 hours earlier and the session (open, pre, post, closed) |
| `GET /api/live?scope=&after=` | Live news since a given item |
| `GET /api/insiders?days=N` | Insider trades by stock and each filing |
| `GET /api/earnings_moves`, `/api/moves` | Expected moves for the earnings calendar and watchlist |
| `GET /api/watchlist`, `POST` or `DELETE /api/watchlist/{sym}` | Read or change the watchlist |
| `GET /api/search?q=` | Symbol search |
| `GET /api/stock/{sym}?days=N` | A stock's main numbers, tiles and lean |
| `GET /api/bars/{sym}?range=&tf=&ext=` | Chart bars (1D, 5D, 1M, 6M, 1Y, 5Y; interval; pre/after hours) |
| `GET /api/details/{sym}`, `/api/quote/{sym}` | Market details and financials; the live bid/ask/last sale |
| `GET /api/news/{sym}?days=N` | The stock's headlines from all sources |
| `GET /api/analysts/{sym}` | Targets, ratings, estimates, calls, past-target record, company forecasts |
| `GET /api/earnreact/{sym}` | Before and after earnings |
| `GET /api/term/{sym}` | Expected move by expiry |
| `GET /api/insiders/{sym}`, `/api/holders/{sym}` | Insider filings; big holders |
| `GET /api/signal/{sym}`, `/api/signals` | Tested buy/sell rules |
| `GET /api/profile/{sym}` | The company summary |
| `GET /api/crypto/overview?days=N` | The crypto view: each coin's price, changes, range and mini chart, and the coins' headlines |
| `GET /api/crypto/coin/{coin}?days=N` | A coin's main numbers (`coin`: BTC, ETH or SOL) |
| `GET /api/crypto/bars/{coin}?range=` | Chart bars (1D, 5D, 1M, 6M, 1Y, 5Y) and where they come from |
| `GET /api/crypto/book/{coin}` | The order book: best 15 bids and asks, the spread and the midpoint |
| `GET /api/crypto/news/{coin}?days=N` | The coin's headlines |
| `GET /api/health`, `/api/debug/alpaca` | Health check; the Alpaca request log |

## What you need

- **Python 3.12 or newer.**
- **A free Alpaca account** ([alpaca.markets](https://alpaca.markets)). Sign up, open the paper-trading dashboard and generate API keys. The keys are used only to download market data and news; the dashboard never trades.
- **An internet connection.** No other API keys or paid data are needed.

## Setup

```bash
git clone https://github.com/harmehak0173/stock-analysis-dashboard.git
cd stock-analysis-dashboard
python -m venv .venv
.venv\Scripts\activate            # Windows
# source .venv/bin/activate       # macOS / Linux
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and paste in your Alpaca keys:

```
ALPACA_API_KEY_ID=your-key-id
ALPACA_API_SECRET_KEY=your-secret-key
```

`.env` is in `.gitignore`, so your keys stay on your computer.

## Run

On Windows, this starts the server in the background and opens your browser:

```
.venv\Scripts\python.exe scripts\news_dashboard.py --open
.venv\Scripts\python.exe scripts\news_dashboard.py --stop
```

On any system:

```
python -m uvicorn dashboard.server:app --host 127.0.0.1 --port 8765
```

Then open <http://127.0.0.1:8765>. For a desktop shortcut on Windows, point it at `.venv\Scripts\pythonw.exe scripts\news_dashboard.py --open`, with the project folder as "Start in".

The first start takes a minute or two while it downloads prices for the market overview. After that, pages open in a few seconds. The server listens on 127.0.0.1 only, so it's reachable from your own computer and not from your network.

## Configuration

| What | Where |
|---|---|
| Alpaca keys | `.env` |
| Watchlist | edited on the page; saved in `data/news/watchlist.json` (it starts with NVDA, TSLA, MU, MUU, QQQ, SPY) |
| Port | `--port` on the uvicorn command; the launcher uses 8765 (`URL` in `scripts/news_dashboard.py`) |
| Idle shutdown | 6 hours (`idle_watch` in `dashboard/server.py`) |
| Theme, chart range, interval, indicators, drawn lines | kept in your browser |
| Server log | `results/dashboard/server.log` (when started with the launcher) |

## Troubleshooting

| Problem | Fix |
|---|---|
| Errors mentioning 401 or 403 from Alpaca | Check the two keys in `.env`; they must be API keys from your Alpaca dashboard. Restart the server after changing them. |
| The first page load is slow | It downloads a year of daily prices for a few hundred stocks once, then saves them. Later starts are fast. |
| A card says a source isn't answering | Yahoo Finance, Nasdaq and OpenInsider sometimes slow down or block heavy use. The card retries; the rest of the page works. |
| Prices look 15 minutes old | Full-market data on the free plan is delayed. The live price uses Yahoo Finance's stream and real-time IEX trades; if the stream is down, a small stock's price can be up to ~15 minutes old, and so can any price after hours and overnight. The news ticker and the last candle use IEX. The status line says which. |
| Pre-market or after-hours bid/ask far apart | IEX is one exchange and quotes thinly outside 9:30 am – 4 pm ET. Check your broker's quote before trading. |
| Port 8765 is busy | Run `scripts\news_dashboard.py --stop` (Windows), or start uvicorn with another `--port`. |
| A change to the code doesn't show | Static files aren't cached, so reload the page. Python changes need a server restart (`--stop`, then `--open`). |

## Project layout

```
dashboard/
  server.py          FastAPI app: every /api endpoint, the request queue, caches, background work
  live.py            live news: Alpaca's news stream, Cision RSS, the "top stocks" list
  prices.py          live prices: Yahoo's stream, IEX WebSocket (30 symbols) and snapshots
  morenews.py        Yahoo Finance and Nasdaq news, merged without repeats
  crypto.py          crypto: Alpaca's prices, bars and order book; Yahoo's daily history
  company.py         company summaries, Wall Street analysts, estimate periods, company forecasts
  headlines.py       what a headline is about, and whether it is good or bad news
  calls.py           analysts' upgrades, downgrades and price targets read from headlines
  signals.py         the lean score
  relevance.py       which stocks a headline is about (it must name them)
  static/
    index.html, app.js           the main page
    stock.html, stock.js         the stock page
    crypto.html, crypto.js       the coin page
    common.js, app.css           shared code (live prices, hover explanations, theme) and styles
    lightweight-charts.js        TradingView Lightweight Charts 4.2.0
scripts/
  news_dashboard.py  start or stop the server and open the page
  alpaca_data.py     reads the Alpaca keys from .env; a small Alpaca client
data/odds/           research results some cards show (see below)
docs/screenshots/    the pictures in this README
```

These are created when it runs and are ignored by git:
- `data/news/`: your watchlist, caches and saved company summaries;
- `results/dashboard/server.log`.

## Research results in `data/odds`

The "Before and after earnings" card cites research from a separate workspace whose scripts aren't in this repository. Its results are in `earnings_drift.json`: what happened to stocks around 52,634 earnings reports (2016–2026).

Without this file, the card still works but leaves out that comparison.

## Limitations

- **23-hour trading:** from 6 Dec 2026 the exchanges trade Sunday 9 pm to Friday 8 pm ET, pausing 8–9 pm each weeknight. The dashboard names the evening pause and the overnight session, counts the overnight session toward the next trading day (so the day's change is measured from that day's 4 pm close) and keeps the buy/sell signal on finished regular sessions.

- **Real-time prices** come from Yahoo Finance's stream, which is unofficial and can stop working, and from IEX, a single exchange. Without Yahoo's stream, small stocks and prices outside regular hours can be about 15 minutes late: the full market tape and the overnight session run that far behind on Alpaca's free plan. Before 9:30 am and after 4 pm ET, IEX's bid and ask can be stale or far apart.
- **Expected moves** use Alpaca's free indicative option prices: close to, but not exactly, the exchanges' quotes.
- **Unofficial sources:** Yahoo Finance, Nasdaq and OpenInsider are public web endpoints, not official APIs. They can change or slow down without notice; the cards say so when a source doesn't answer.
- **Crypto** prices come from Alpaca's own crypto venue, a small share of all crypto trading: its prices follow the market, but its order book and volume are its own. The daily history comes from Yahoo Finance; when Yahoo doesn't answer, the longer charts fall back on Alpaca's daily bars from 2021, whose highs and lows can be far off, and the coin page says so.
- **Coverage:** US-listed stocks and funds (Alpaca's list), three coins (Bitcoin, Ether and Solana), plus Canadian press releases.
- **Platform:** built and tested on Windows 11 with Python 3.12. The server runs anywhere Python does; the `--stop` command is Windows-only.
- **Backtests:** the results above come from historical data with simple cost assumptions. Real fills, taxes and currency conversion change them.

## Disclaimer

This project is for information and education. Nothing in it is investment advice. Trading is risky, and past results, including the backtests above, don't guarantee future ones. Data can be delayed, incomplete or wrong, so check prices with your broker before you trade.

## License

[MIT](LICENSE). The bundled TradingView Lightweight Charts 4.2.0 (`dashboard/static/lightweight-charts.js`) is © TradingView, Inc., under the Apache License 2.0.
