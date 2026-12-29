# House Money

A party game website for a game night with 5 to 40 people. Guests play on their own phones. A host runs the night from another phone. A big screen on a TV or projector shows the questions. Everyone starts with $100 of the house's play money, called Bear Bucks, and three rounds of games pay more. A live auction at the end spends it on real prizes. With 11 players and the sample questions, plan on about 80 minutes.

![The evening: join, trivia, movies, math race, auction, champion. Every round pays into one balance, and the auction spends it.](docs/screenshots/evening.png)

## What it looks like

| | |
|---|---|
| <img src="docs/screenshots/screen-lobby.jpg" alt="Big screen before the game: the code to scan, and every player's bear, with snowballs in the air"> | <img src="docs/screenshots/screen-answer.jpg" alt="Big screen after a question: the right answer, how many picked each, and the three fastest"> |
| Everyone picks a bear. While they wait, they can throw snowballs at each other on the big screen. | The answer goes up for everyone at once, with the three fastest. |
| <img src="docs/screenshots/screen-auction.jpg" alt="Big screen during the auction: prize number, high bid, who has it, seconds left"> | <img src="docs/screenshots/screen-champion.jpg" alt="Last screen: the champion with a crown in the middle, everyone else on both sides with their prizes and winnings"> |
| The auction runs itself: high bid, who has it, seconds left. | Whoever won the most in the games is champion. |

| Pick a bear | Answer | Bid | Host |
|---|---|---|---|
| <img src="docs/screenshots/phone-bears.jpg" alt="A phone with a page of bears to choose from" width="200"> | <img src="docs/screenshots/phone-question.jpg" alt="A phone with a question and four large answers" width="200"> | <img src="docs/screenshots/phone-bid.jpg" alt="A phone during the auction: high bid, your money, bid buttons" width="200"> | <img src="docs/screenshots/host-auction.jpg" alt="The host's phone during the auction, with Sell now and Cancel this one" width="200"> |

![How a question pays: $20 for a right answer, $5 more for the fastest three, and a bonus for the most right in the round.](docs/screenshots/question.png)

![The auction: show the prize, phones light up, someone bids, the clock goes back to 8 seconds, going once, going twice, sold.](docs/screenshots/auction.png)

## What you need

- **A computer that stays on** all evening. Windows, Mac or Linux. It runs the game. It must not go to sleep.
- **A TV or projector** plugged into that computer, or into another one on the same Wi-Fi.
- **Phones.** One per player, on the same Wi-Fi as the computer. Or give the game a public web address (see [Put it on the internet](#put-it-on-the-internet-optional)). A person without a phone can team up with someone.
- **Small real prizes** for the auction.
- **Internet**, for the movie round. The clips play from YouTube.

## Start it in five minutes

The first start downloads a few things, so do it before the night, not during it.

**1. Install Docker Desktop.** Docker is a free-to-install program that runs the game in a sealed box, so you don't have to install anything else. Get it from [docker.com](https://www.docker.com/products/docker-desktop/), open it, and wait until it says it is running. Docker has its own terms for large companies.

**2. Get the code.** On this project's GitHub page, press **Code**, then **Download ZIP**. Unzip it. Then open a terminal (a window where you type commands) in that folder:

- Windows: right-click inside the folder and choose **Open in Terminal**.
- Mac: open Terminal, type `cd ` with a space, drag the folder onto the window, and press Enter.
- Linux: right-click inside the folder and open a terminal there.

**3. Set the host code.** The host code is the password for running the game. Make a file called `.env` from the example:

```
copy .env.example .env
notepad .env
```

On Mac, use `cp .env.example .env` and then `open -e .env`. On Linux, use `cp .env.example .env` and then `nano .env`.

Change `change-me` in the `PARTY_KEY` line to your own code, and save. Letters or digits, at least six. Capital letters count. The game will not start while it still says `change-me`.

**4. Start the game.**

```
docker compose up -d
```

To check it, run `docker compose logs web`. It should say `Uvicorn running`. If it says `The party can't start`, the sentence after it says what to fix.

**5. Find the computer's address.** This is a number such as `192.168.0.10` that other devices on your Wi-Fi use to reach it.

| Computer | Command | What to read |
|---|---|---|
| Windows | `ipconfig` | `IPv4 Address` under your Wi-Fi or Ethernet adapter. Skip adapters with `vEthernet` or `WSL` in the name |
| Mac | `ipconfig getifaddr en0` | The number it prints. If it prints nothing, look in System Settings, Wi-Fi, Details |
| Linux | `hostname -I` | The first number |

**6. Open the big screen.** On the computer with the TV, open `http://192.168.0.10:8000/screen` with your own number in place of `192.168.0.10`. Type the host code and press **Start the screen**.

Do not use `localhost` here. The big screen puts its own address in the square code that guests scan, and `localhost` means "this computer" to every phone. The screen will tell you that phones can't open it.

**7. Try a phone.** Scan the code on the screen. If the page doesn't load:

- Windows may ask whether to let Docker through the firewall (the guard that blocks other devices). Allow it on private networks. Your home Wi-Fi should be set to Private.
- Check that the phone is on the same Wi-Fi. A "guest" Wi-Fi often stops devices from seeing each other.

To stop the game, run `docker compose down`. The saved game stays. (Adding `-v` to that command erases it.)

## Make it yours

Two files in the folder hold your party. Edit them in any text editor.

**`party.toml`** has the name (up to 30 characters), the address guests type (leave it empty at home), and the number of minutes you tell guests to plan on.

**`questions.toml`** has the questions. It comes with samples, and it explains its own format:

- one `[warmup]` practice question, which pays nothing
- any number of `[[trivia]]` questions, each with 1 right and 3 wrong answers
- any number of `[[movies]]` clips, each with a title, year, YouTube video id, start second and 5 wrong titles

The math problems are made by the game.

After a change, restart:

```
docker compose restart web
```

If you have already tried the game, also tap **More**, **Start over with nobody joined** on the host page, because old answers would count for the new questions. A mistake in either file stops the start. `docker compose logs web` names the entry to fix.

Then open `/key` and type the host code. It lists every answer. Print it as your backup answer sheet and keep it out of sight. Test every movie clip on the big screen, because some videos can't be embedded or get taken down.

Your questions are only as secret as `questions.toml`. If you publish your copy of this project, guests can read the answers.

## The pages

| Page | Who uses it | What it does |
|---|---|---|
| `/` | Guests | Join with a name, answer, then bid. |
| `/host` | Hosts | Start games, open each question, reveal answers, run the auction. |
| `/admin` | Hosts | Fix money and names, remove players, restart games, clear the auction. |
| `/screen` | The TV | Questions, movie clips, countdown, standings, the auction. |
| `/key` | Hosts | Every answer. |

Every page except `/` asks for the host code.

## Games and money

Everyone starts with $100, whenever they join.

| Game | Length | Time | Pays |
|---|---|---|---|
| Warm-up | 1 question | 10 s | Nothing. It is practice. |
| Trivia | 20 sample questions | 10 s each | $20 for a right answer, $5 more for the three fastest. |
| Guess the Movie | Your clips, six choices each | 10 s of clip, then 10 s more | Same as trivia. |
| Math Race | 15 multiplication problems, the hardest last | 4 minutes | $10 for each right answer, added when the race ends. |

- When a round ends, the three with the most right also get $150, $100 and $50. Time only breaks ties.
- A host can throw out a trivia or movie question. It then pays nothing.
- Whoever wins the first round gets a gold bear for the rest of the night.

## The auction

- The hosts type in the number of prizes, up to 60. The rules on screen show it.
- The first bid is $10 or more. The smallest raise is $10, then $25 from $100, $50 from $300 and $100 from $600.
- Nobody can bid more than they have. A bid can't be taken back.
- A prize opens with 20 seconds. Every bid puts the clock back to 8 seconds. At zero it sells to the high bid.
- A host can sell now, cancel a prize, undo a sale, or start a prize again that nobody won.
- Money left at the end is worth nothing. The champion is whoever won the most in the games.

## How long it takes and how many prizes

With 11 players, 20 trivia questions, 20 movie clips and 25 prizes, plan on about 85 minutes. The 10 sample clips save about 5 of those. Fewer questions or prizes make it shorter. Each prize takes a little over a minute. If you change the length, change `minutes` in `party.toml`.

For 11 players, 22 to 26 prizes worked best in testing. That testing used made-up players. Other group sizes are untested. A starting point is about two prizes per player, and fewer for a big group so the night doesn't drag. The host page shows the money in the room and about how much that is per prize.

## Put it on the internet (optional)

At home, the same Wi-Fi is enough. For guests on mobile data, or for phones that stay awake during the game, give it an `https` address. See [docs/HOSTING.md](docs/HOSTING.md).

On plain home Wi-Fi, a phone's screen turns off on its own timer. Ask guests to set auto-lock to 5 minutes or more. Opening the page again picks up where they were.

## Running the night

Read [docs/RUNNING-THE-NIGHT.md](docs/RUNNING-THE-NIGHT.md) before guests arrive. It has a checklist and what to do when something breaks.

## How the code is laid out

One Python server (FastAPI) and plain HTML, CSS and JavaScript. There is no build step. Phones ask the server for news about once a second.

| Path | Contents |
|---|---|
| `party.toml`, `questions.toml` | Your party |
| `app/main.py` | The server, scoring and money |
| `app/auction.py` | The auction rules |
| `app/content.py` | Reads your two files and makes the math problems |
| `app/bears.py`, `app/titles.py` | The bears to choose from, and the funny titles |
| `app/static/` | The pages, styles, scripts and art |
| `tests/`, `e2e/` | Rules tests, and browser tests |
| `docs/` | Guides and pictures |

The whole game is one dictionary in the server's memory. Every change is also written to `state.json`, with the copy before it in `state.bak`. Docker keeps both in a volume (its own storage space) named `saved`, so a restart picks up where it stopped. There is no database.

## Tests

```
pip install -r requirements.txt pytest httpx
pytest tests
```

The tests need Python 3.11 or newer, and Node.js to check the rules that guests see. [CONTRIBUTING.md](CONTRIBUTING.md) has the browser tests.

## Limits

- One server process. Do not add workers or copies, because the game lives in memory.
- Play money only. It is not for real money or gambling.
- A private game for people you know. The host code is the only login.
- The movie round needs internet and uses YouTube embeds.
- Phones need to reach the computer, by Wi-Fi or a public address.
- Not affiliated with, or endorsed by, any film, studio or person. The bears are playful nods to them.

## License

[MIT](LICENSE). The fonts, Big Shoulders and Figtree, are under the SIL Open Font License 1.1: see [licenses/](licenses/).
