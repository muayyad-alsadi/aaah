<<< @b
pkg/cli.py
<<<<<<< SEARCH
def run_build(args):
...body
    return err
=======
def run_build(args):
...body
    return f"build: {err}"
>>>>>>> REPLACE

pkg/util.py:80-110
<<<<<<< SEARCH
    return None
=======
    return err
>>>>>>> REPLACE
>>> @b
