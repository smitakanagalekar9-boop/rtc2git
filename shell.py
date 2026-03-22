import logging
import os
import subprocess
import sys

logger = logging.getLogger(__name__)
encoding = os.environ.get('RTC2GIT_ENCODING', 'utf-8')


def execute(command, outputfile=None, mode="w"):
    """Execute a shell command. Optionally tee stdout to outputfile."""
    logger.debug("Executing: %s", command)
    try:
        result = subprocess.run(
            command,
            shell=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        output = result.stdout.decode(encoding, errors='replace')
        if outputfile:
            with open(outputfile, mode, encoding=encoding) as f:
                f.write(output)
        if result.returncode != 0:
            logger.warning("Command exited %d:\n%s", result.returncode, output[-2000:])
        return result.returncode
    except Exception as exc:
        logger.error("Failed to run command: %s\n%s", command, exc)
        return -1


def getoutput(command):
    """Execute a shell command and return stdout lines as a list."""
    logger.debug("getoutput: %s", command)
    try:
        result = subprocess.run(
            command,
            shell=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        output = result.stdout.decode(encoding, errors='replace')
        return [line for line in output.splitlines() if line.strip()]
    except Exception as exc:
        logger.error("getoutput failed: %s\n%s", command, exc)
        return []


def quote(text):
    """Wrap text in double quotes (cross-platform safe)."""
    return '"%s"' % text.replace('"', '\\"')
