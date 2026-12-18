# Contributing to diytracker

Thanks for helping out. diytracker is a non-commercial calendar of DIY, punk
and underground shows in Switzerland. You don't have to write code to help.

## Without code

The [Help out](https://diytracker.ch/en/contribute/) page on the site lists
small jobs that need no account at all: venues and bands we are missing
details for, regions we know nothing about, testing and proofreading. Answer
in the form under each task; it goes straight to us.

Issues labelled [`No Code`](https://github.com/lucaggett/diytracker/labels/No%20Code)
are the same kind of job, for people who prefer GitHub. **Answer in a comment
on the issue** and someone else puts it into the repo.

Missing show or wrong details on the site? Write to info@diytracker.ch.

## With code

1. **Pick an [issue](https://github.com/lucaggett/diytracker/issues)** and
   comment that you're taking it. `good first issue` marks the small ones. If
   you have your own idea, open an issue first so we can agree on it before
   you put time in.
2. **Fork the repo and set it up** with the
   [quick start](docs/development.md#quick-start). You get sample data and
   three logins.
3. **Work on a branch**, not on your fork's `main`.
4. **Run the [checks](docs/development.md#checks)** before you push.
5. **Open a pull request** against `main`. Drafts are fine if you want early
   feedback. On your first one, CI may wait until it is approved.

[docs/architecture.md](docs/architecture.md) explains where things are.

### What to keep in mind

- **One topic per pull request.** Small ones get reviewed faster.
- **Fixing a bug? Add a test** that fails without the fix.
- **Text on the site is in four languages.** Wrap new strings in `_()` and
  fill in all three `.po` files ([how](docs/development.md#translations)). Not
  sure about a translation? Say so in the pull request.
- **Changing a model needs a migration**
  ([how](docs/development.md#schema-changes)).
- **Show times are Swiss local time, not UTC.** See
  [Two clocks](docs/architecture.md#two-clocks).
- **Services don't commit.** Routes and commands do, through `unit_of_work()`.
- **Never commit real data:** no databases, `.env` files, logs or email
  addresses. Use `seed-dev` data in examples and screenshots.
- **Go easy on venue websites.** Test scrapers against a saved page in
  `tests/fixtures/`, not by requesting the site over and over.

### After the merge

A merge to `main` can go live on diytracker.ch automatically. If your change
needs a manual step on the server, describe it in the pull request.

## License

diytracker is licensed under the [AGPL-3.0 or later](LICENSE). By opening a
pull request you agree that your contribution is too.

## Security problems

Please don't open a public issue. See [SECURITY.md](SECURITY.md).
