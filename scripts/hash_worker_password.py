"""Create a password hash for the Cloudflare ADMIN_PASSWORD_HASH secret."""
import getpass

from werkzeug.security import generate_password_hash


def main():
    password = getpass.getpass("New owner password (16+ characters): ")
    if len(password) < 16:
        raise SystemExit("Use a password with at least 16 characters.")
    confirmation = getpass.getpass("Confirm owner password: ")
    if password != confirmation:
        raise SystemExit("Passwords do not match.")
    print(generate_password_hash(password))


if __name__ == "__main__":
    main()
