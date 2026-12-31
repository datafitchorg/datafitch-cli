"""
datafitch_cli: write, test and publish DataFitch plugins from your own editor, and send files to streams.

The command is ``datafitch`` (see ``datafitch --help``). The pieces:

- ``rules``     the plugin rules the server enforces, as data (rules.json)
- ``manifest``  the plugin.yaml checks (level 1)
- ``static``    the code checks (level 2), using the same linter the server runs
- ``runner``    runs a plugin on CSV inputs the way the server's test runner does
- ``compare``   compares a run's output with a test case's expected rows (level 3)
- ``package``   a plugin folder on disk <-> the draft the server stores
- ``client``    the DataFitch API, authenticated with an API key
- ``transfer``  resumable uploads and the agent's calls
- ``sync``      a folder kept in step with a stream (``data sync`` and the agent)
- ``agent``     the local agent: config, heartbeat loop, service files
- ``cli``       the commands
"""

__version__ = "0.2.0"
