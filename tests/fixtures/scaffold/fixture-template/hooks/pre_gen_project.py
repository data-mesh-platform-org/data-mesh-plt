import sys

if "{{ cookiecutter.repo_name }}" == "bad":
    print("ERROR: repo_name 'bad' is refused", file=sys.stderr)
    sys.exit(1)
