import configparser
import logging
import os
import sys

configfilepath = 'config.ini'
logFolder = 'Logs'
historyFolder = 'History'

_config = None

logger = logging.getLogger(__name__)


def get():
    global _config
    if _config is None:
        _config = Config()
    return _config


def reset():
    global _config
    _config = None


class ComponentBaseLineEntry:
    def __init__(self, component, baseline, componentname, baselinename):
        self.component = component
        self.baseline = baseline
        self.componentname = componentname
        self.baselinename = baselinename

    def __str__(self):
        return "ComponentBaseLineEntry[component=%s, baseline=%s, componentname=%s, baselinename=%s]" % \
               (self.component, self.baseline, self.componentname, self.baselinename)


class Config:
    def __init__(self):
        self._parse()

    def _parse(self):
        parser = configparser.ConfigParser(allow_no_value=True)
        parser.read(configfilepath)

        # [RTC]
        rtc = parser['RTC']
        self.scmcommand = rtc.get('ScmCommand', 'lscm')
        self.repo = rtc.get('Repo', '')
        self.user = rtc.get('User', '')
        self.password = rtc.get('Password', '')
        self.workspace = rtc.get('Workspace', '')
        self.encoding = rtc.get('encoding', '')
        self.rtcversion = int(rtc.get('RTCVersion', '5'))
        self.stored = rtc.getboolean('Stored', False)
        self.includecomponentroots = rtc.getboolean('IncludeComponentRoots', False)
        self.useexistingworkspace = rtc.getboolean('UseExistingWorkspace', False)

        # [Migration]
        migration = parser['Migration']
        self.streamtomigrate = migration.get('StreamToMigrate', '')
        self.previousstream = migration.get('PreviousStream', '')
        self.initialcomponentbaselines = self._parse_initial_baselines(migration)
        self.useprovidedhistory = migration.getboolean('UseProvidedHistory', False)
        self.useautomaticconflictresolution = migration.getboolean('UseAutomaticConflictResolution', False)
        self.maxchangesetstoaccepttogether = int(migration.get('MaxChangeSetsToAcceptTogether', '10'))
        self.workitemprefix = migration.get('WorkItemPrefix', '')

        # [Git]
        git = parser['Git'] if 'Git' in parser else {}
        self.gitreponame = git.get('RepoName', self.streamtomigrate + '_migrated')
        self.directory = git.get('Directory', os.path.join(os.getcwd(), 'migration_workspace'))

        # Stream UUID will be collected at login time
        self.streamuuid = None

        # Validate
        if not self.repo:
            sys.exit("Error: 'Repo' must be set in [RTC] section of config.ini")
        if not self.streamtomigrate:
            sys.exit("Error: 'StreamToMigrate' must be set in [Migration] section of config.ini")
        if not self.workspace:
            sys.exit("Error: 'Workspace' must be set in [RTC] section of config.ini")

        self._setup_logging()
        self._ensure_dirs()

    def _parse_initial_baselines(self, section):
        """Parse optional ComponentName=BaselineName pairs under [Migration]."""
        entries = []
        for key, value in section.items():
            if key.lower() not in ('streamtomigrate', 'previousstream', 'useprovidedhistory',
                                   'useautomaticconflictresolution', 'maxchangesetstoaccepttogether',
                                   'workitemprefix') and value:
                entries.append(ComponentBaseLineEntry(None, None, key, value))
        return entries

    def _setup_logging(self):
        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s  %(levelname)s  %(name)s: %(message)s',
            handlers=[
                logging.StreamHandler(sys.stdout),
                logging.FileHandler(os.path.join(self._logdir(), 'migration.log'), encoding='utf-8'),
            ]
        )

    def _logdir(self):
        d = os.path.join(self.directory, logFolder)
        os.makedirs(d, exist_ok=True)
        return d

    def _historydir(self):
        d = os.path.join(self.directory, historyFolder)
        os.makedirs(d, exist_ok=True)
        return d

    def _ensure_dirs(self):
        os.makedirs(self.directory, exist_ok=True)
        self._logdir()
        self._historydir()

    def getlogpath(self, filename):
        return os.path.join(self._logdir(), filename)

    def gethistorypath(self, filename):
        return os.path.join(self._historydir(), filename)

    def collectstreamuuids(self):
        """Resolve stream name → UUID via the RTC CLI."""
        import shell
        command = "%s --show-alias n --show-uuid y list streams -r %s -m 100" % (self.scmcommand, self.repo)
        lines = shell.getoutput(command)
        for line in lines:
            if self.streamtomigrate in line:
                # UUID appears in parentheses e.g. (_abc123)
                import re
                match = re.search(r'\(_([a-zA-Z0-9\-]+)\)', line)
                if match:
                    self.streamuuid = match.group(1)
                    logger.info("Resolved stream '%s' → UUID: %s", self.streamtomigrate, self.streamuuid)
                    return
        sys.exit("Error: Could not resolve UUID for stream '%s'" % self.streamtomigrate)
