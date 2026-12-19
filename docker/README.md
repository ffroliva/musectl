# musectl in a container

The [Dockerfile](Dockerfile) builds an image that runs musectl apart from the host: its own
Python, Chromium and ffmpeg, a non-root user, and the musectl home in a named volume. No image
is published; it is built from a checkout. [What is verified](#what-is-verified) states what has
and has not been run.

The commands below run from the root of the checkout.

## Build

```sh
docker compose -f docker/docker-compose.yml build
```

The image installs the dependency versions locked in `uv.lock` and whatever source the
checkout holds. To run a published release, build from its tag. An image stays as built until
it is rebuilt. A rebuild with `--no-cache` also installs the Debian packages again; the base
image is pinned by digest and changes only with the Dockerfile.

## Sign in

```sh
xhost +local:
docker compose -f docker/docker-compose.yml run --rm login
xhost -local:
```

`auth login` opens a browser window, so this step needs a display. On Windows with WSLg, run it
from inside WSL with `X11_SOCKET=/mnt/wslg/.X11-unix` set. Sign-in inside the container is not
verified, and neither is the use of a `session.json` made on the host.

## Run a command

```sh
mkdir -p docker/output
docker compose -f docker/docker-compose.yml run --rm run musectl auth status
docker compose -f docker/docker-compose.yml run --rm run musectl voice tts "The lights came on." --voice Helio --out-file lights.mp3
```

Files are written to `docker/output` on the host, or to the folder named by `MUSECTL_OUTPUT`.
The container writes as user id 1000, so on Linux that folder must be writable by it. A
generation command spends quota, as it does on the host.

## MCP server

A client starts the server as a child process. For Claude Desktop, with `<checkout>` replaced
by the absolute path of the checkout:

```json
{
  "mcpServers": {
    "musectl": {
      "command": "docker",
      "args": ["compose", "-f", "<checkout>/docker/docker-compose.yml", "run", "--rm", "-T", "mcp"]
    }
  }
}
```

Build the image before the client first starts it. The tools write to `/output`, and the paths
they return are paths inside the container.

The image sets `MUSECTL_MCP_SPEND=false`, so the server offers no tool that spends quota. To
offer them, add `"-e", "MUSECTL_MCP_SPEND=true"` before `"mcp"` in the arguments. This setting
covers the MCP server only, not the commands above.

## What is isolated, and what is not

- A container sees the home volume and the output folder, not the rest of the host's files. No
  port is published, and no host network or extra capability is used.
- The network is not restricted: whatever runs inside can reach any address the host can.
- The saved session in the volume is usable by whatever runs inside the container, and by
  anyone who can run Docker on the host.
- The `login` service also gets the host's X11 socket. A program with that access can read and
  control other windows on that display.
- Chromium runs without its sandbox. Playwright passes `--no-sandbox` unless the sandbox is
  asked for, and musectl does not ask for it, in the container or on the host.
- Telemetry follows the same settings as on the host
  ([Privacy](../docs/PRIVACY.md)). `MUSECTL_TELEMETRY=0` turns it off.

`docker compose -f docker/docker-compose.yml down --volumes` deletes the volume, and with it the
saved session.

## What is verified

The [`Docker image` workflow](../.github/workflows/docker.yml) builds the image on Linux (amd64)
and then, with the container's network off, checks the version, the shipped documentation,
ffmpeg, a headless Chromium launch with its sandbox state, the 12 MCP tools offered with
spending off, the non-root user and the writable folders. It also reads every layer for session
files, browser captures and musectl home content, and prints the image size. The result of its
latest run is the evidence; this page does not repeat it.

Not verified: sign-in inside the container, the X11 and WSLg paths, a host session used in the
container, any request to muse.ai, any generation, an MCP client on the host, other processor
architectures, and Docker Desktop on Windows or macOS.
