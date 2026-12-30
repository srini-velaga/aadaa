# aadaa

A read-only personal finance tracker, still in development. It runs entirely on
your computer with made-up data. You don't need a cloud account, a bank login or
any API keys.

To see what it does and how it was built, read the [case study](docs/case-study.md).

## Prerequisites

These steps are for macOS with [Homebrew](https://brew.sh). Do them once.

```sh
brew install fnm
brew install --cask docker-desktop
echo 'eval "$(fnm env --use-on-cd)"' >> ~/.zshrc
curl -LsSf https://astral.sh/uv/0.9.28/install.sh | sh
```

Open Docker Desktop and leave it running. Then open a **new** terminal and
install Node:

```sh
fnm install 24.24.0
```

On Linux, or if you already have some of these tools, see
[other ways to install the tools](docs/development.md#installing-the-tools).

## Set up

```sh
git clone https://github.com/srini-velaga/aadaa.git
cd aadaa
npm install -g pnpm@11.25.0
uv python install
make doctor
make setup
```

`make doctor` checks your tools. Every line should start with `OK`.

Next, create the local database and fill it with sample accounts. The first line
saves a random database password in `.env`, which Git ignores.

```sh
printf '\nDEMO_DB_PASSWORD=%s\n' "$(openssl rand -hex 24)" >> .env
make db-up db-migrate db-demo db-seed
```

## Run

```sh
make dev
```

Open http://127.0.0.1:3000/overview. Overview should show net worth, and **Trends** the spending.

Press Ctrl-C to stop the app, then run `make down` to stop the database. Your
data is kept. Next time, you only need Docker Desktop running and `make dev`.

## If something goes wrong

| Problem | Fix |
| --- | --- |
| `make doctor` shows `FAIL` for a version | Open a new terminal in the project folder and try again. For uv, `which uv` should show `~/.local/bin/uv`. |
| `make doctor` shows `FAIL` for Docker | Open Docker Desktop and wait until it says it is running. |
| `Cannot use 127.0.0.1:3000` or another port | Stop the program using that port, or change the port in `.env`. |
| `role "finance_demo_reader" already exists` | The database is already set up. Run `make db-seed`, then `make dev`. |
| The overview shows **Net worth could not be loaded.** or a login fails | Check that the API is running and `.env` matches the database. If needed, [start again with an empty database](docs/development.md#start-again-with-an-empty-database). |

## Learn more

- [Development guide](docs/development.md): all commands, tests, database and API client
- [Contributing](CONTRIBUTING.md): branches, reviews and CI
- [Design guide](docs/design.md): what the pages show and how they look
- [Design decisions](docs/adr/README.md): the rules behind the figures, sign-in and storage
