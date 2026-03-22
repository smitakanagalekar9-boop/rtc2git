# rtc2git — Stream-Level Migration Fork

> **Fork of [rtcTo/rtc2git](https://github.com/rtcTo/rtc2git)**  
> Customised for IBM i teams migrating large RTC streams to GitHub **in one go** instead of component-by-component.

---

## What is different from the original?

| Feature | Original `rtcTo/rtc2git` | This fork |
|---|---|---|
| Migration unit | One **component** at a time | Entire **stream** at once |
| Git history order | Grouped by component | Global chronological order (true delivery date) |
| Large-stream support | Needs multiple runs / scripts | Single run across all components |
| IBM i / AS400 friendly | Yes | Yes (inherits all original behaviour) |
| Resume support | Manual | Automatic (detects existing git repo) |

### Why does this matter?

The original tool loops over each RTC component, collects its changesets, commits them, then moves to the next component. For a stream with many components this means:

1. Git history is **grouped by component** — you cannot see the true cross-component delivery order.
2. You must run the tool N times (once per component) or wrap it in a shell script.
3. Large streams with thousands of changesets across dozens of components are error-prone.

This fork collects changesets from **all components simultaneously**, merges them into a **single global timeline sorted by delivery date**, and replays them as one unified Git history.

---

## Requirements

- Python **3.6+**
- IBM RTC CLI (`lscm` or `scm`) installed and on your `PATH`
- Access to your RTC server
- A GitHub repository to push to (created separately)

---

## Quick Start

### 1. Clone this repository

```bash
git clone https://github.com/smitakanagalekar9-boop/rtc2git.git
cd rtc2git
```

### 2. Create `config.ini`

```bash
cp config.ini.minimum.sample config.ini
```

Edit `config.ini` with your RTC details:

```ini
[RTC]
Repo      = https://your-rtc-server:9443/ccm
User      = your_username
Password  = your_password
Workspace = MigrationWorkspace   # no spaces!

[Migration]
StreamToMigrate = YourStreamName  # no spaces!

[Git]
Directory = C:\temp\migration
RepoName  = YourStreamName_git
```

See `config.ini.sample` for all available options with descriptions.

### 3. Run the migration

```bash
python migration.py
```

The tool will:
1. Log in to RTC
2. Create (or reuse) an RTC workspace covering the whole stream
3. Collect changesets from **every component** in the stream
4. Sort them all into a single date-ordered timeline
5. Accept each changeset into the workspace and make a Git commit
6. Rename the branch to `main` when finished

### 4. Push to GitHub

```bash
cd <Directory>/<RepoName>
git remote add origin https://github.com/<your-org>/<your-repo>.git
git push -u origin main
```

---

## Configuration Reference

### [RTC] section

| Key | Required | Default | Description |
|---|---|---|---|
| `Repo` | ✅ | — | RTC server URL |
| `User` | ✅ | — | RTC username |
| `Password` | ✅ | — | RTC password |
| `Workspace` | ✅ | — | Workspace name (no spaces) |
| `ScmCommand` | | `lscm` | Use `lscm` or `scm` |
| `RTCVersion` | | `5` | Set `6` for RTC 6.x+ |
| `Stored` | | `False` | `True` if credentials already stored via `scm login` |
| `IncludeComponentRoots` | | `False` | Include component root folders |
| `UseExistingWorkspace` | | `False` | Reuse an existing workspace |
| `encoding` | | system default | File encoding e.g. `UTF-8` |

### [Migration] section

| Key | Required | Default | Description |
|---|---|---|---|
| `StreamToMigrate` | ✅ | — | Stream name or UUID (no spaces) |
| `PreviousStream` | | — | For incremental / release-stream scenarios |
| `UseProvidedHistory` | | `False` | Supply history files for guaranteed order |
| `UseAutomaticConflictResolution` | | `False` | Auto-batch accept on conflict |
| `MaxChangeSetsToAcceptTogether` | | `10` | Max batch size for conflict resolution |
| `WorkItemPrefix` | | — | Prefix for commit messages e.g. `AP-` |

### [Git] section

| Key | Required | Default | Description |
|---|---|---|---|
| `RepoName` | | `<StreamName>_git` | Name of the git repo folder |
| `Directory` | | `./migration_workspace` | Parent folder for the git repo |

---

## Resuming an interrupted migration

If the migration is interrupted (network error, RTC timeout, manual Ctrl+C), simply rerun:

```bash
python migration.py
```

The tool detects the existing `.git` directory and resumes automatically.  
Changesets already committed are skipped (their `accepted` flag is stored in memory per-run, but Git history ensures duplicates are avoided by the `--accept-missing-changesets` flag).

---

## Known limitations (inherited from upstream)

- Stream and workspace names **must not contain spaces**. If they do, clone and rename them first.
- Very large streams (> 10 000 changesets) may be slow. Consider using [rtc2gitcli](https://github.com/rtcTo/rtc2gitcli) (Java-based) for those.
- The RTC CLI `compare` command sometimes returns changesets in a slightly wrong order. Set `UseProvidedHistory = True` and supply history files to work around this.
- Binary files are loaded into git as-is. Use `.gitattributes` to mark them accordingly after migration.

---

## Troubleshooting

### Login fails
- Check `Repo`, `User`, `Password` in `config.ini`.
- Ensure the RTC CLI is installed and `lscm help` works.
- Try `Stored = True` after running `lscm login -r <Repo> -u <User> -P <Password>` manually.

### "No components found in stream"
- Verify the stream name matches exactly (case-sensitive, no spaces).
- The RTC user must have read access to the stream.

### Merge conflicts during accept
- Set `UseAutomaticConflictResolution = True`.
- Or load the workspace in Eclipse, resolve manually, then resume.

### Encoding errors
- Set `encoding = UTF-8` in `config.ini`.
- Or set the environment variable `RTC2GIT_ENCODING=UTF-8`.

---

## Differences from upstream at a glance

```
rtcFunctions.py
  ImportHandler.getallchangeentriesforstream()   ← NEW
      Collects changesets from all components at once,
      returns a single list sorted by date.

migration.py
  _run_migration()
      Calls getallchangeentriesforstream() instead of
      looping per-component. One accept+commit pass
      covers the whole stream.
```

---

## License

MIT — same as the upstream [rtcTo/rtc2git](https://github.com/rtcTo/rtc2git).
