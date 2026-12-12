# Development

## Work locally

```sh
git clone https://github.com/OpenFiddles/FlairiumOS.git
cd FlairiumOS
./flarium doctor
./build --check
```

Use `./build --check` before longer builds. It verifies the source pins and host
tools without producing a disk image.

## Validate changes

Run the smallest relevant test script first:

| Area | Command or script |
| --- | --- |
| Host/build checks | `./flarium doctor` |
| Disk image | `./flarium smoke` |
| Installer | `python3 scripts/test-installer.py` |
| AirCake | `python3 scripts/test-aircake.py` |
| Motion | `python3 scripts/test-motion.py` |
| Image structure | `python3 scripts/check-image.py` |

Do not run a full image build when a focused script covers the changed behavior.

## Documentation

The detailed subsystem notes live in `docs/`. The `wiki/` directory in this
repository is a wiki-ready export that can be reviewed through pull requests.
Keep page titles and navigation synchronized when a subsystem changes.

## Publishing the wiki

GitHub wiki pages live in a separate `<repository>.wiki.git` repository. To
publish the reviewed files:

```sh
git clone https://github.com/OpenFiddles/FlairiumOS.wiki.git /tmp/flarium-wiki
cp -a wiki/. /tmp/flarium-wiki/
cd /tmp/flarium-wiki
git add .
git diff --cached --stat
git commit -m "Publish FlairiumOS wiki"
git push origin master
```

The default branch for a GitHub wiki is normally `master`. If the clone reports
an existing branch name, push to that branch instead.
