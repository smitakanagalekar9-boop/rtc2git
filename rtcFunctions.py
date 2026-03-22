"""
rtcFunctions.py  –  Stream-level RTC → Git migration helpers
=============================================================

Key change vs upstream rtc2git
-------------------------------
The original tool iterates one component at a time:  for each component it
determines a baseline, runs `compare`, collects changesets, and commits them.
This means the final Git history is grouped by component, **not** by real
delivery date across the whole stream.

This fork collects changesets from **all components simultaneously**, merges
them into a single global timeline sorted by date, then accepts and commits
them in that global order.  The result is a single Git history that mirrors
what actually happened on the RTC stream, regardless of which component
each changeset touched.
"""

import logging
import os
import re
import sys
from enum import Enum, unique

import configuration
import shell
import sorter
from configuration import ComponentBaseLineEntry
from gitFunctions import Commiter, Differ

logger = logging.getLogger(__name__)

loginCredentialsCommand = "-u '%s' -P '%s'"


# ---------------------------------------------------------------------------
# Login / initialiser
# ---------------------------------------------------------------------------

class RTCInitializer:

    @staticmethod
    def initialize():
        RTCLogin.loginandcollectstreamuuid()
        workspace = WorkspaceHandler()
        config = configuration.get()

        if config.useexistingworkspace:
            logger.info("Using existing workspace '%s'", config.workspace)
            workspace.load()
        else:
            workspace.createandload(config.streamuuid, config.initialcomponentbaselines)


class RTCLogin:

    @staticmethod
    def loginandcollectstreamuuid():
        global loginCredentialsCommand
        config = configuration.get()

        if not config.stored:
            header = "%s login -r %s " % (config.scmcommand, config.repo)
            exitcode = shell.execute(header + loginCredentialsCommand % (config.user, config.password))
            if exitcode != 0:
                logger.warning("Login failed with quotes, retrying without.")
                loginCredentialsCommand = "-u %s -P %s"
                exitcode = shell.execute(header + loginCredentialsCommand % (config.user, config.password))
                if exitcode != 0:
                    sys.exit("Login failed. Check credentials and RTC server URL.")

        config.collectstreamuuids()

    @staticmethod
    def logout():
        config = configuration.get()
        if not config.stored:
            shell.execute("%s logout -r %s" % (config.scmcommand, config.repo))


# ---------------------------------------------------------------------------
# Workspace management
# ---------------------------------------------------------------------------

class WorkspaceHandler:

    def __init__(self):
        self.config = configuration.get()

    def createandload(self, stream, componentbaselineentries=None):
        config = self.config
        shell.execute("%s create workspace -r %s -s %s %s" % (
            config.scmcommand, config.repo, stream, config.workspace))

        if componentbaselineentries:
            self.setcomponentstobaseline(componentbaselineentries, stream)
        else:
            handler = ImportHandler()
            self.setcomponentstobaseline(
                handler.determineinitialbaseline(stream), stream)
        self.load()

    def load(self):
        config = self.config
        command = "%s load -r %s %s --force" % (config.scmcommand, config.repo, config.workspace)
        if config.includecomponentroots:
            command += " --include-root"
        logger.info("Loading workspace: %s", command)
        shell.execute(command)
        logger.info("Workspace loaded.")

    def setcomponentstobaseline(self, componentbaselineentries, streamuuid):
        config = self.config
        for entry in componentbaselineentries:
            logger.info("Setting component '%s' to baseline '%s'",
                        entry.componentname, entry.baselinename)
            cmd = ("%s set component -r %s -b %s %s stream %s %s "
                   "--overwrite-uncommitted") % (
                config.scmcommand, config.repo, entry.baseline,
                config.workspace, streamuuid, entry.component)
            shell.execute(cmd)

    def setnewflowtargets(self, streamuuid):
        config = self.config
        logger.info("Setting flow targets to stream %s", streamuuid)
        if not self._hasflowtarget(streamuuid):
            shell.execute("%s add flowtarget -r %s %s %s" % (
                config.scmcommand, config.repo, config.workspace, streamuuid))

        flowarg = "b" if config.rtcversion >= 6 else ""
        cmd = ("%s set flowtarget -r %s %s --default %s --current %s %s") % (
            config.scmcommand, config.repo, config.workspace,
            flowarg, flowarg, streamuuid)
        shell.execute(cmd)

    def _hasflowtarget(self, streamuuid):
        config = self.config
        cmd = ("%s --show-uuid y --show-alias n list flowtargets -r %s %s") % (
            config.scmcommand, config.repo, config.workspace)
        for line in shell.getoutput(cmd):
            parts = line.split('"')
            uuidpart = parts[0].split()
            if uuidpart and streamuuid in uuidpart[0].strip("()_"):
                return True
        return False


# ---------------------------------------------------------------------------
# Change acceptance
# ---------------------------------------------------------------------------

class Changes:

    latest_accept_command = ""

    @staticmethod
    def accept(logpath, *changeentries):
        for entry in changeentries:
            logger.info("Accepting: %s", entry.tostring())

        revisions = "".join(" " + e.revision for e in changeentries)
        config = configuration.get()
        Changes.latest_accept_command = (
            "%s accept --verbose --overwrite-uncommitted "
            "--accept-missing-changesets --no-merge "
            "--repository-uri %s --target %s --changes%s"
        ) % (config.scmcommand, config.repo, config.workspace, revisions)

        exitcode = shell.execute(Changes.latest_accept_command, logpath, "a")
        if exitcode == 0:
            for e in changeentries:
                e.setAccepted()
            return True
        return False

    @staticmethod
    def discard(*changeentries):
        config = configuration.get()
        revisions = "".join(" " + e.revision for e in changeentries)
        exitcode = shell.execute(
            "%s discard -w %s -r %s -o%s" % (
                config.scmcommand, config.workspace, config.repo, revisions))
        if exitcode == 0:
            for e in changeentries:
                e.setUnaccepted()

    @staticmethod
    def tostring(*changes):
        msg = "Changes:\n" + "\n".join(c.tostring() for c in changes)
        logger.info(msg)


# ---------------------------------------------------------------------------
# Stream-level import handler  ←  KEY CUSTOMISATION
# ---------------------------------------------------------------------------

class ImportHandler:
    """
    Collects changesets from **all components of a stream** at once,
    merges them into a single global timeline, then accepts + commits
    each changeset in chronological order.

    The original tool looped over each component independently and
    committed its changesets before moving to the next component.
    This fork produces a unified history that reflects the true delivery
    order across the whole stream.
    """

    def __init__(self):
        self.config = configuration.get()
        self.acceptlogpath = self.config.getlogpath("accept.txt")

    # ------------------------------------------------------------------
    # Component/baseline discovery
    # ------------------------------------------------------------------

    def getcomponentbaselineentriesfromstream(self, stream):
        """Return a list of ComponentBaseLineEntry for every component in *stream*."""
        config = self.config
        filename = config.getlogpath("StreamComponents_%s.txt" % stream)
        cmd = ("%s --show-alias n --show-uuid y list components -v -m 500 -r %s %s") % (
            config.scmcommand, config.repo, stream)
        shell.execute(cmd, filename)

        entries = []
        skippedfirstrow = False
        islinewithcomponent = 2
        component = baseline = componentname = baselinename = ""

        with open(filename, 'r', encoding=shell.encoding) as fh:
            for line in fh:
                cleanedline = line.strip()
                if not cleanedline:
                    continue
                if not skippedfirstrow:
                    skippedfirstrow = True
                    continue

                parts = line.split('"')
                uuidpart = parts[0].split()

                if islinewithcomponent % 2 == 0:
                    component = uuidpart[3].strip()[1:-1] if len(uuidpart) > 3 else ""
                    componentname = parts[1] if len(parts) > 1 else ""
                else:
                    idx = 7 if config.rtcversion >= 6 else 5
                    baseline = uuidpart[idx].strip()[1:-1] if len(uuidpart) > idx else ""
                    baselinename = parts[1] if len(parts) > 1 else ""

                    if baseline and component:
                        entries.append(ComponentBaseLineEntry(
                            component, baseline, componentname, baselinename))
                        component = baseline = componentname = baselinename = ""

                islinewithcomponent += 1

        logger.info("Found %d components in stream '%s'", len(entries), stream)
        return entries

    def determineinitialbaseline(self, stream):
        """For each component in *stream*, find its oldest baseline."""
        config = self.config
        pattern = re.compile(r'\(_([\w-]+)\)')
        entries = self.getcomponentbaselineentriesfromstream(stream)

        creds = ""
        if not config.stored:
            creds = loginCredentialsCommand % (config.user, config.password)

        for entry in entries:
            logger.info("Determining initial baseline for component '%s'", entry.componentname)
            cmd = ("scm --show-alias n --show-uuid y list baselines "
                   "--components %s -r %s %s -m 20000") % (
                entry.component, config.repo, creds)
            lines = shell.getoutput(cmd)
            lines.reverse()  # oldest first

            for line in lines:
                m = pattern.search(line)
                if m:
                    entry.baseline = m.group(1)
                    entry.baselinename = "Auto-detected initial baseline"
                    logger.info("  → %s", line.strip())
                    break

        return entries

    # ------------------------------------------------------------------
    # Stream-level changeset collection  ←  CORE CHANGE
    # ------------------------------------------------------------------

    def getallchangeentriesforstream(self, componentbaselineentries):
        """
        Collect changesets from *all* components simultaneously and return
        a single list sorted by delivery date (global timeline).

        Original behaviour: one component at a time → separate commit runs.
        New behaviour: all components → merged global timeline.
        """
        all_changes = {}  # revision → ChangeEntry

        logger.info("=" * 60)
        logger.info("Collecting changesets from %d components (stream-level mode)",
                    len(componentbaselineentries))
        logger.info("=" * 60)

        for entry in componentbaselineentries:
            logger.info("Fetching changesets for component: %s (baseline: %s)",
                        entry.componentname, entry.baselinename)
            entries = self._getchangeentriesofbaseline(entry.baseline)
            new_count = 0
            for ce in entries:
                if ce.revision not in all_changes:
                    all_changes[ce.revision] = ce
                    new_count += 1
            logger.info("  → %d new changesets collected (total so far: %d)",
                        new_count, len(all_changes))

        # Global sort by date – single unified timeline
        sorted_changes = sorted(all_changes.values(), key=lambda c: c.date)

        logger.info("Total unique changesets across all components: %d", len(sorted_changes))
        return sorted_changes

    def readhistory(self, componentbaselineentries, streamname):
        if not self.config.useprovidedhistory:
            logger.warning(
                "UseProvidedHistory=False – merge conflicts are more likely. "
                "See https://github.com/rtcTo/rtc2git/wiki/Getting-your-History-Files"
            )
            return None

        historyuuids = {}
        for entry in componentbaselineentries:
            history = self._gethistory(entry.componentname, streamname)
            historyuuids[entry.component] = history
        return historyuuids

    @staticmethod
    def getchangeentriestoaccept(missingchangeentries_dict, history):
        """
        If history is provided, sort by component history order then merge
        by date.  Otherwise simply sort all changesets by date.
        """
        if history:
            historywithobjects = {}
            for comp, uuids in history.items():
                objs = [missingchangeentries_dict[u]
                        for u in uuids if u in missingchangeentries_dict]
                historywithobjects[comp] = objs
            return sorter.tosortedlist(historywithobjects)
        else:
            changes = list(missingchangeentries_dict.values())
            changes.sort(key=lambda c: c.date)
            return changes

    # ------------------------------------------------------------------
    # Acceptance + commit loop
    # ------------------------------------------------------------------

    def acceptchangesintoworkspace(self, changeentries):
        total = len(changeentries)
        if total == 0:
            logger.info("No changesets to accept – stream is up to date.")
            return 0

        logger.info("Starting stream-level acceptance of %d changesets", total)
        accepted = 0

        for i, entry in enumerate(changeentries, 1):
            if entry.isAccepted():
                continue

            if not Changes.accept(self.acceptlogpath, entry):
                logger.error(
                    "Failed to accept changeset %s. Load workspace in Eclipse "
                    "to resolve conflicts, then rerun with resume.", entry.revision)
                self._prompt_user_abort(entry)

            if not Differ.has_diff():
                logger.warning("No git diff after accepting %s – reloading workspace.", entry.revision)
                WorkspaceHandler().load()
                if not Differ.has_diff():
                    logger.warning("Still no diff – skipping commit for %s", entry.revision)
                    self._prompt_user_abort(entry)

            Commiter.addandcommit(entry)
            accepted += 1
            logger.info("[%d/%d] Committed changeset %s by %s",
                        i, total, entry.revision[:8], entry.author)

        logger.info("Stream migration complete. Committed %d changesets.", accepted)
        return accepted

    # ------------------------------------------------------------------
    # Conflict helpers
    # ------------------------------------------------------------------

    def _collect_changes_to_resolve_conflict(self, failed_entry, all_entries):
        config = self.config
        batch = [failed_entry]
        idx = all_entries.index(failed_entry) + 1
        while len(batch) < config.maxchangesetstoaccepttogether and idx < len(all_entries):
            candidate = all_entries[idx]
            if not candidate.isAccepted():
                batch.append(candidate)
            idx += 1
        return batch

    @staticmethod
    def _prompt_user_abort(change):
        logger.info("Last accept command:\n  %s", Changes.latest_accept_command)
        logger.info("Equivalent git commit:\n  %s", Commiter.getcommitcommand(change))
        answer = input("Continue anyway? [Y/N]: ").strip().lower()
        if answer != 'y':
            sys.exit("Aborted. Rerun with resume after fixing the issue.")

    # ------------------------------------------------------------------
    # Low-level compare / parse
    # ------------------------------------------------------------------

    def _getchangeentriesofbaseline(self, baseline):
        return self._getchangeentries(CompareType.baseline, baseline)

    def _getchangeentriesofstream(self, streamuuid):
        return self._getchangeentries(CompareType.stream, streamuuid)

    def _getchangeentries(self, comparetype, value):
        config = self.config
        dateformat = "yyyy-MM-dd HH:mm:ss"
        outfile = config.getlogpath("Compare_%s_%s.txt" % (comparetype.name, value))
        cmd = (
            "%s --show-alias n --show-uuid y compare ws %s %s %s "
            "-r %s -I swc -C @@{name}@@{email}@@ --flow-directions i "
            '-D @@"%s"@@'
        ) % (config.scmcommand, config.workspace, comparetype.name,
             value, config.repo, dateformat)
        shell.execute(cmd, outfile)
        return ImportHandler._parsechangeentries(outfile)

    @staticmethod
    def _parsechangeentries(outputfilename):
        separator = "@@"
        expected_separators = 5
        entries = []
        component = "unknown"
        componentprefix = "Component ("

        with open(outputfilename, 'r', encoding=shell.encoding) as fh:
            currentline = ""
            sep_count = 0
            for line in fh:
                clean = line.strip()
                if not clean:
                    continue
                if clean.startswith(componentprefix):
                    length = len(componentprefix)
                    component = clean[length:clean.index(")", length)]
                else:
                    sep_count += clean.count(separator)
                    if currentline:
                        currentline += os.linesep
                    currentline += clean
                    if sep_count >= expected_separators:
                        parts = currentline.split(separator)
                        revision = parts[0].strip()[1:-1]
                        author = parts[1].strip()
                        email = parts[2].strip()
                        comment = parts[3].strip()
                        date = parts[4].strip()
                        entries.append(ChangeEntry(revision, author, email, date, comment, component))
                        currentline = ""
                        sep_count = 0
        return entries

    def _gethistory(self, componentname, streamname):
        path = self.config.gethistorypath("History_%s_%s.txt" % (componentname, streamname))
        if not os.path.isfile(path):
            logger.warning("History file not found: %s – skipping.", path)
            return []
        with open(path, 'r', encoding=shell.encoding) as fh:
            revisions = [l.strip() for l in fh if l.strip()]
        revisions.reverse()  # oldest first
        return revisions


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

class ChangeEntry:
    def __init__(self, revision, author, email, date, comment, component="unknown"):
        self.revision = revision
        self.author = author
        self.email = email
        self.date = date
        self.comment = comment
        self.component = component
        self._accepted = False

    def getgitauthor(self):
        return shell.quote("%s <%s>" % (self.author, self.email))

    def setAccepted(self):
        self._accepted = True

    def setUnaccepted(self):
        self._accepted = False

    def isAccepted(self):
        return self._accepted

    def tostring(self):
        return "[%s] %s | %s | %s | %s" % (
            self.component, self.date, self.author,
            self.revision[:8], self.comment[:60])


@unique
class CompareType(Enum):
    baseline = 1
    stream = 2
    workspace = 3
