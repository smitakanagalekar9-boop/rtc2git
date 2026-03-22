import logging
import os

import shell

logger = logging.getLogger(__name__)


class Commiter:

    @staticmethod
    def initialcommit():
        shell.execute('git add -A')
        shell.execute('git commit -m "Initial empty commit" --allow-empty')

    @staticmethod
    def addandcommit(changeentry):
        shell.execute('git add -A')
        message = Commiter._buildcommitmessage(changeentry)
        author = changeentry.getgitauthor()
        date = changeentry.date
        command = 'git commit -m %s --author=%s --date="%s" --allow-empty' % (
            shell.quote(message), author, date)
        logger.info("Committing: %s", message[:80])
        shell.execute(command)

    @staticmethod
    def _buildcommitmessage(changeentry):
        import configuration
        config = configuration.get()
        comment = changeentry.comment
        prefix = config.workitemprefix
        if prefix and changeentry.revision:
            comment = "%s%s %s" % (prefix, changeentry.revision, comment)
        return comment

    @staticmethod
    def getcommitcommand(changeentry):
        message = Commiter._buildcommitmessage(changeentry)
        author = changeentry.getgitauthor()
        date = changeentry.date
        return 'git commit -m %s --author=%s --date="%s" --allow-empty' % (
            shell.quote(message), author, date)

    @staticmethod
    def get_untracked_statuszlines():
        lines = shell.getoutput('git status -z')
        return lines

    @staticmethod
    def restore_shed_gitignore(statuszlines):
        pass  # placeholder for .jazzignore → .gitignore conversion

    @staticmethod
    def branch(branchname):
        shell.execute('git checkout -b "%s"' % branchname)

    @staticmethod
    def checkout(branchname):
        shell.execute('git checkout "%s"' % branchname)


class Differ:

    @staticmethod
    def has_diff():
        lines = shell.getoutput('git status --porcelain')
        return len(lines) > 0
