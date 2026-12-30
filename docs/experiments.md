# Can the restored vault reproduce every file?

All **27 clean restores** reproduced every relative path, file type and file byte. VaultGuard rejected **12 of 12 damaged archives** and left no files or staging folders in their restore destinations.

[Raw measurements](../benchmarks/results.csv) · [Experiment source](../benchmarks/run.py)

## Repeat the experiment

Run from the repository root on Linux with Python 3.10 or newer. The script uses a temporary directory and synthetic files. It needs no account, network connection or existing vault.

```sh
PYTHONPATH=src python3 benchmarks/run.py > my-results.csv
```

A successful run prints a CSV header and 39 observations. The script stops with an error if a comparison fails, a damaged archive restores successfully or any restore residue remains. Empty cells indicate measurements that do not apply to that trial.

## Size and elapsed time

Each vault contains about 1 KB of repetitive Markdown per note, ten topic folders, an empty folder, a settings file and a 128 KiB binary attachment generated with seed 42. Input size counts file bytes. ZIP size includes the inventory, digests and ZIP headers.

| Notes | Level | Input bytes | ZIP bytes | Pack (s) | Restore (s) | Exact restores |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 0 | 230,972 | 252,824 | 0.0099 | 0.0049 | 3/3 |
| 100 | 6 | 230,972 | 158,355 | 0.0172 | 0.0064 | 3/3 |
| 100 | 9 | 230,972 | 158,355 | 0.0175 | 0.0061 | 3/3 |
| 1,000 | 0 | 1,131,872 | 1,347,224 | 0.0886 | 0.0688 | 3/3 |
| 1,000 | 6 | 1,131,872 | 401,761 | 0.1244 | 0.0663 | 3/3 |
| 1,000 | 9 | 1,131,872 | 401,712 | 0.1291 | 0.0613 | 3/3 |
| 10,000 | 0 | 10,158,872 | 12,336,224 | 1.3991 | 0.9876 | 3/3 |
| 10,000 | 6 | 10,158,872 | 2,867,768 | 1.2716 | 0.7369 | 3/3 |
| 10,000 | 9 | 10,158,872 | 2,866,532 | 1.4589 | 1.0270 | 3/3 |

The table shows median wall time across three trials per combination on Linux x86-64 with CPython 3.12.16 and zlib 1.4. The script rotates level order across trials. Level 0 stores each member uncompressed. Levels 6 and 9 use DEFLATE. Pack includes creating and verifying the archive. Restore includes extracting, checking digests and publishing the new directory. A separate comparison after timing checks every path and file against the original. Ownership, permissions and timestamps are outside this comparison.

At 10,000 notes, level 6 reduced the input size by 71.8%. Level 9 saved only another 1,236 bytes. Vaults with mostly images or PDFs may see much smaller savings. The attachment makes up over half the smallest vault and less than 2% of the largest, so the ratio also reflects a changing mix of content.

## Corruption trials

Each trial starts with a fresh copy of the same uncompressed 100-note ZIP. The script flips the lowest bit of one byte halfway through a selected member. Ten trials cover different notes, one covers the attachment and one covers the manifest. The CSV records the zero-based byte offset. Each trial gets an empty parent directory, which the script inspects immediately after the restore attempt.

These trials cover accidental single-bit changes. ZIP checksums can catch these before the manifest comparison runs. A [separate test](../tests/test_archive.py) rewrites a member with a valid ZIP checksum and a stale SHA-256 digest to exercise the manifest check.

## Limits

Three runs on one shared machine give a local baseline. Filesystem caches were warm and concurrent load varied. For example, restoring 10,000 notes at level 9 took between 0.55 and 2.47 seconds. These samples cannot establish which level is fastest. Timing excludes encryption, cloud transfers, scheduling and an application launch. A successful byte comparison does not establish that every plugin will work on another computer.

## Interrupted read-back

Can the previous backup survive a failed verification when the retention limit is one? The [interruption experiment](../benchmarks/interruption.py) uses an isolated local rclone backend. It writes a first snapshot, changes a note and uploads a second version. A test double then returns only a prefix of the newly uploaded file and raises an error in place of the normal download. Every trial restores the prior snapshot by name, retries the backup, restores the revision and checks retention.

```sh
PYTHONPATH=src python3 benchmarks/interruption.py > my-interruptions.csv
```

With rclone 1.60.1-DEV, the previous version and the revised note were recoverable in **5 of 5 trials**, at read-back cutoffs of 0%, 25%, 50%, 75% and 99%. The median retry plus restore time was 2.39 s. [See all five measurements](../benchmarks/interruption.csv).

One untracked upload remained per trial because a backup that fails verification never enters the deletion ledger. This trades additional storage for preserving earlier verified data. The experiment simulates a failed transfer at the storage boundary. It does not measure network latency, provider outages or remote consistency.
