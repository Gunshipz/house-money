# Running the night

For whoever is running the game. "Your address" is what guests type: the computer's address with `:8000`, or your public address. The big screen is your address plus `/screen`. The host page is your address plus `/host`.

## Before the first guest

1. Plug in the computer. Set it to never sleep while plugged in, including when a laptop lid closes. Pause system updates and turn on Do Not Disturb.
2. Start Docker Desktop. Run `docker compose up -d` in the game folder.
3. Turn the TV sound up. Open your address plus `/screen` in a browser, type the host code, and press **Start the screen**.
4. Stand where guests will stand and scan the code. People have to walk up to the TV: about 5 feet from a 43 inch TV, 8 feet from a 65 inch one.
5. Sign in to the host page on every phone and laptop you might use, before anyone can watch you type the code.
6. Try it with two phones. Play a movie clip or two. Then tap **More**, **Start over with nobody joined**.
7. Print `/key` and put it in a bag, out of sight. It has the answers.

## What to say to guests

1. "Scan the code on the TV, type your name and pick a bear."
2. "Set your phone's auto-lock to 5 minutes or more." Phones only stay awake by themselves on an `https` address.
3. "If your phone locks or dies, open the page again and type the same name. Your money is still there."
4. "Once you tap an answer, it's locked. No looking things up and no calling out answers."
5. "Spend your money in the auction at the end. Money left over is worth nothing."

## The TV

| What you see | Do this |
|---|---|
| The page is closed, frozen or the wrong size | Open the big screen again and press **Start the screen**. It picks up where the game is. Ctrl and 0 (Cmd and 0 on a Mac) fixes the zoom |
| The page isn't full screen any more | Click anywhere on it |
| It says phones can't open `localhost` | Open it by the computer's address instead |
| A movie clip doesn't play | Host page: **Play the clip again**. Still nothing? Reveal it, then **Don't count this question** |
| No sound | Check the TV, then the computer. If the big screen says "Sound off" in the corner, press M on the computer |

## Players

| What you see | Do this |
|---|---|
| Someone's phone died or locked | Open the page again. If it asks, type the same name and tap **Yes, that's me**. The money is still there |
| Someone borrowed a phone and can't get back in | Same name, **Yes, that's me**. If it says someone is already playing, wait 30 seconds |
| A rude or silly name | **Players**, **Edit**, type a new name, **Save** |
| A wall of made-up players | **More**, **Close the door to new players**. Then **Players**: **Edit**, **Remove** for each one. They can't come back while the door is closed |
| Two phones are playing as one person | The host page says so. If one is somebody else: **Keep the first phone**. Fix the money under **Players**, **Edit**. If both are theirs: **Both are theirs** |
| "The hosts kept this name for another phone" | If it really is them on a new phone: **Players**, **Edit**, **Remove**. They join again with the same name and the money is still there |
| "I answered that and it didn't count!" | After the answer shows, the host page lists who picked what, and who sent nothing. If they're right: **Players**, **Edit**, **Add money**, $20 |

## Money and prizes

| What you see | Do this |
|---|---|
| Sold to the wrong person, or the wrong prize | **Undo**, beside that sale. Then **Start Prize ... again** |
| Someone's balance is wrong | **Players**, **Edit**, **Add money** or **Take money away**, **Save** |
| The high bidder walked out | **Cancel this one**, then start the prize again |
| A bad question | **Don't count this question**, right after the answer shows |

## Hosts

| What you see | Do this |
|---|---|
| Your phone died | Another host phone carries on. The game is not stored on your phone |
| Someone who shouldn't has the host code | **More** shows how many host pages are open. To lock them out, change `PARTY_KEY` in `.env`, then run `docker compose up -d`. The game is kept, and every host types the new code |
| "Too many wrong codes" | Someone is guessing. Phones already signed in still work. A new one waits five minutes |

## The computer and the network

| What you see | Do this |
|---|---|
| One phone says Reconnecting | Wait. It keeps trying, and it says so if an answer didn't make it |
| Every phone says Reconnecting | Check that the computer is awake, on the Wi-Fi and running Docker Desktop. Then `docker compose up -d` |
| The computer restarted | Start Docker Desktop, then `docker compose up -d`. The game picks up where it was. Check that the computer's address did not change |
| The network dropped during bidding | The clock on that prize keeps running on the server. If it sold while people were cut off, press **Undo** and start it again |
| The network dropped during the math race | Answers typed meanwhile are sent when the phone is back. If the race ended first, fix it under **Players**, **Edit** |
| The movie clips stop but everything else works | The internet is down. Skip the movie round or play it later |
| Nothing works for five minutes | Play it by hand, below |

## Playing it by hand

1. One host reads the questions from the printed answer sheet. Everyone writes their answer on paper and holds it up.
2. The other host keeps the money on paper: $100 to start, $20 for each right answer. Skip the $5 for speed.
3. Movies: act out or quote the scene, or skip the round.
4. Most right in a round gets $150, then $100, then $50.
5. Run the auction out loud. Hold up the prize, take bids of $10 or more, count down from five, and write down who paid what.
