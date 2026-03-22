"""
migration.py  –  Orchestrates a full RTC stream → Git migration
================================================================

Usage:
    python migration.py

The tool reads config.ini, logs into RTC, loads the workspace (resetting
all components to their oldest baseline), then collects changesets from
EVERY component simultaneously, sorts them by date into a single unified
timeline, and replays them as individual Git commits.

Resume:
    If a previous run exists in the configured git directory, the migration
    automatically resumes from where it left off.
"""

import logging
import os
import sys

import configuration
import gitFunctions
import rtcFunctions
import shell

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Public entry-points
# ---------------------------------------------------------------------------

def start():
    config = configuration.get()
    gitdir = os.path.join(config.directory, config.gitreponame)

    if _is_git_repo(gitdir):
        logger.info("Existing git repository found – resuming migration.")
        resume(config, gitdir)
    else:
        logger.info("No existing repository found – starting fresh migration.")
        initialize(config, gitdir)


def initialize(config, gitdir):
    os.makedirs(gitdir, exist_ok=True)
    os.chdir(gitdir)

    # Init git repo
    shell.execute("git init")
    shell.execute('git config user.email "rtc2git@migration.local"')
    shell.execute('git config user.name "rtc2git migrator"')

    # Login + load workspace
    rtcFunctions.RTCInitializer.initialize()

    _run_migration(config)


def resume(config, gitdir):
    os.chdir(gitdir)
    _run_migration(config)


# ---------------------------------------------------------------------------
# Core migration logic
# ---------------------------------------------------------------------------

def _run_migration(config):
    handler = rtcFunctions.ImportHandler()

    logger.info("=" * 60)
    logger.info("Stream-level RTC → Git migration")
    logger.info("Stream : %s", config.streamtomigrate)
    logger.info("Repo   : %s", config.repo)
    logger.info("=" * 60)

    # 1. Discover all components in the stream
    componentbaselines = handler.getcomponentbaselineentriesfromstream(
        config.streamuuid or config.streamtomigrate)

    if not componentbaselines:
        sys.exit("Error: No components found in stream '%s'. Check config and permissions." %
                 config.streamtomigrate)

    logger.info("Found %d components in stream '%s'",
                len(componentbaselines), config.streamtomigrate)
    for entry in componentbaselines:
        logger.info("  • %s", entry.componentname)

    # 2. Collect changesets from ALL components → single global timeline
    logger.info("-" * 60)
    logger.info("Collecting changesets from all components simultaneously …")
    all_changes = handler.getallchangeentriesforstream(componentbaselines)

    if not all_changes:
        logger.info("No changesets found. The stream may already be empty or already migrated.")
        rtcFunctions.RTCLogin.logout()
        return

    logger.info("Total changesets to migrate: %d", len(all_changes))

    # 3. Apply optional history-file ordering
    history = handler.readhistory(componentbaselines, config.streamtomigrate)
    if history:
        changes_dict = {c.revision: c for c in all_changes}
        all_changes = rtcFunctions.ImportHandler.getchangeentriestoaccept(changes_dict, history)

    # 4. Accept + commit in a single pass over the unified timeline
    logger.info("-" * 60)
    logger.info("Accepting and committing %d changesets …", len(all_changes))
    accepted = handler.acceptchangesintoworkspace(all_changes)

    # 5. Rename default branch to 'main'
    _ensure_main_branch()

    # 6. Logout
    rtcFunctions.RTCLogin.logout()

    logger.info("=" * 60)
    logger.info("Migration finished.  %d commits in Git repository.", accepted)
    logger.info("Repository: %s", os.getcwd())
    logger.info("=" * 60)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _is_git_repo(path):
    return os.path.isdir(os.path.join(path, '.git'))


def _ensure_main_branch():
    """Rename 'master' to 'main' if needed (modern Git convention)."""
    current = shell.getoutput("git rev-parse --abbrev-ref HEAD")
    if current and current[0].strip() == "master":
        shell.execute("git branch -m master main")
        logger.info("Renamed branch 'master' → 'main'")


# ---------------------------------------------------------------------------
# Entry-point
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    start()
