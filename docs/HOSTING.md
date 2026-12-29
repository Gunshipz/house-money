# Where to host it

The game is one small web server. Three ways to reach it, simplest first.

| Way | Who can join | What you need |
|---|---|---|
| Same Wi-Fi only | People in the house | Nothing extra |
| Cloudflare tunnel | Anyone with the address | A Cloudflare account and a domain name on it |
| Your own reverse proxy | Anyone with the address | A server, a domain name and HTTPS |

With an `https` address, phones can keep their screens awake during the game. On plain `http` they turn off on their own timer.

## Same Wi-Fi only

This is what the [README](../README.md) sets up. Guests use `http://` plus the computer's address plus `:8000`. Leave `address` empty in `party.toml`.

## Cloudflare tunnel

A tunnel is a small program that connects out from your computer to Cloudflare. Cloudflare then gives it a public `https` address. You don't open any port on your router.

1. In the Cloudflare dashboard, go to **Networking** > **Tunnels**.
2. Click **Create Tunnel** and give it a name.
3. Cloudflare shows install commands. You don't need to run them. You only need the token, the long code inside those commands. You can also find it later: select the tunnel, and on the **Overview** tab use the **Tunnel token** card.
4. Put the token in `.env`:

   ```
   TUNNEL_TOKEN=paste-it-here
   ```

5. In the tunnel, under **Routes**, click **Add route** and choose **Published application**. For **Hostname**, enter a subdomain and pick your domain. For **Service URL**, enter `http://web:8000`. Click **Add route**.
6. In `party.toml`, set `address` to that public address, such as `"https://party.example.com"`. Without this, the code on the big screen can show the wrong address.
7. Start both:

   ```
   docker compose -f docker-compose.yml -f compose.tunnel.yml up -d
   ```

8. If the game was already running, run `docker compose restart web` so it reads `party.toml` again. Then open the public address on a phone with Wi-Fi turned off.

Use the same two `-f` files for later `up` and `down` commands. Cloudflare changes its menus from time to time. Their [tunnel guide](https://developers.cloudflare.com/tunnel/get-started/) is the current word.

## Your own reverse proxy

A reverse proxy is a web server, such as Caddy or nginx, that holds your HTTPS certificate and passes visitors on to the game.

1. Point the proxy at port 8000 of the computer running the game.
2. Set `address` in `party.toml` to your `https` address, then `docker compose restart web`.
3. If the proxy runs on the same machine, change the ports line in `docker-compose.yml` to `["127.0.0.1:8000:8000"]`, so the game is only reachable through the proxy.

The game does not use WebSockets, so no special proxy settings are needed for them.

## On the public internet

- The host code is the only login. Use a long one.
- Guests join with only a name. Close the door to new players (host page, **More**) once everyone is in.
- Take it offline after the party: `docker compose down` (with both `-f` files if you use the tunnel).

## Keep one worker

Run exactly one copy of the server with one worker. The game lives in its memory. Two copies would be two different games.

## Back up the saved game

The game is saved in a Docker volume named `saved`. To copy it into the current folder:

```
docker compose cp web:/app/data/state.json .
```

To put a copy back:

```
docker compose stop web
docker compose cp state.json web:/app/data/state.json
docker compose start web
```

`docker compose down` keeps the volume. `docker compose down -v` deletes it. Docker ties the volume to the folder's name, so renaming the folder starts an empty game.

## Updating

Don't update while people are playing. A restart interrupts everyone, and a new version may not read a half-finished night.

1. Copy the saved game, as above.
2. Keep your `.env`, `party.toml` and `questions.toml`.
3. Get the new code into the same folder. With git: `git pull`. With a ZIP: copy the new files over the old ones, but not over your `party.toml` and `questions.toml`.
4. Rebuild and start: `docker compose up -d --build` (add both `-f` files if you use the tunnel).
