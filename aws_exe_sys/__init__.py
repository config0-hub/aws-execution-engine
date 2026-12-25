import logging

# The Lambda runtime leaves the root logger at WARNING, which drops INFO lines.
# Set the level on the engine's own logger only, so botocore stays quiet.
logging.getLogger("aws_exe_sys").setLevel(logging.INFO)
