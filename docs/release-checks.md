# Verify a warehouse release

Use a clean checkout or an extracted ZIP in a writable folder with Python 3.10 or newer. These checks need only the Python standard library. The first run fetches the [organizer’s pinned revision](https://github.com/isc-chlangle/sc-developer-contest-setup/tree/90f15b90705043aab2cd79092db925acc3604a62/dataset).

~~~sh
python -B check_release.py
~~~

The [runner](../check_release.py) checks the source manifest and the sizes and SHA-256 hashes of 16 files before preparing 14 verified extracts. It prepares data before discovering tests, so a missing dataset cannot silently remove cases from the run. Any error, failure, skip, expected failure or missing required test fails the check. The final lines show elapsed time and the result.

- **Shelf life.** A lot with 21 days at dispatch fails. A lot with 22 qualifies.
- **Monday.** After the B02 count, readiness rises from 82 to 91 of 200. Ten orders gain coverage. Evergreen Grocers’ December 27 order ending 0833 needs three gingerbread packs and has two available.
- **Receipt timing.** A receipt date that would close the forward-looking Golden Oven comparison requires confirmation before any write. The test uses a database double to check that boundary.
- **Golden Oven.** The allocator rebuilds 200 tickets for each early quantity from 0 to 430. It checks the recorded results and printable handoff. A [separate check](../test_release_checks.py) reconstructs changes from the embedded data without calling the allocator or the browser logic. Only 14 adds Lakeview to the entire 12-pack plan. At 15 the total is higher and Evergreen 1a39 loses coverage.

To use another machine’s complete verified download cache offline, add `--cache /path/to/.contest-cache`. Point to the folder containing the revision directory. The runner checks each file again and leaves the supplied cache unchanged. Exclude downloaded data and generated extracts from the distributable ZIP.

## Full installation

The [workflow](../.github/workflows/release.yml) also tests the two decisions in a browser. To repeat those checks locally after the Python tests, use Node.js and Playwright with Chromium. If using an installed Chrome browser, set `CHROME_PATH` to its executable.

~~~sh
python -B prepare_replay.py
node verify_golden_callback.cjs demo/Golden-Oven.html output/offers
node verify_monday_decisions.cjs demo/Corner-Pantry-walkthrough.local.html output/receiving
~~~

The first check exercises both answers by keyboard at three screen widths and verifies the affected store tickets. The second uses an isolated replay and checks the receipt preview, cancellation, retained draft and confirmation. Both save evidence in the chosen output folders.

For the [full installation](../README.md), start Docker with Linux containers and allow internet access for images and Workbench. In the project folder run the following command in place of the first one.

~~~sh
python -B check_release.py --workbench
~~~

After the tests pass, this runs the existing [disposable IRIS verifier](../verify_rest.py) with Workbench. It requires a successful exit, **35 of 80 baskets** and all three gauges at **53% expiring inventory, 60% supplier on time and 89% outdoor humidity**. The final elapsed time covers that entire verification, including setup and cleanup. It does not measure time to the first usable ticket. It never signs into the public guest demo.

## Automated runs

[Warehouse release checks](../.github/workflows/release.yml) uses a fresh Ubuntu runner and read-only repository access. Pushes and pull requests run the Python and Chrome checks. Pushes to main, a release/ branch or any tag also run the full installation. Choose **Actions → Warehouse release checks → Run workflow** to request a full installation on another branch. Check the commit and the completed steps in the run summary. Look for the basket and gauge results to confirm an IRIS installation. The workflow has no deployment or publication step.
