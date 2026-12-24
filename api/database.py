import os

from semantiguard.manifest import ROOT

# The proxy writes its decisions to the same place (semantiguard.events); point both at one DATABASE_URL.
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///" + os.path.join(ROOT, "sqli_logs.db").replace(os.sep, "/"))
