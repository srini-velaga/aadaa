.PHONY: doctor setup
doctor:
	@sh scripts/doctor.sh

setup:
	pnpm install --frozen-lockfile
	uv sync --locked --all-packages
	@test -e .env || (umask 077 && cp -n .env.example .env)
