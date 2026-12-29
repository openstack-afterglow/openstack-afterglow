# A throwaway Keystone on SQLite for test_retired_role_migration.py; the test names and labels it.
FROM python:3.12-slim
RUN pip install --no-cache-dir keystone==29.1.0 gunicorn==27.0.1
RUN mkdir -p /etc/keystone \
 && printf '[database]\nconnection=sqlite:////dev/shm/db.sqlite\n[identity]\npassword_hash_rounds=4\n[cache]\nenabled=false\n' > /etc/keystone/keystone.conf
# The application reads the command line too, so gunicorn takes its options from a file.
RUN printf 'wsgi_app = "keystone.wsgi.api:application"\nbind = "0.0.0.0:5000"\ntimeout = 120\n' > /gunicorn.conf.py
WORKDIR /
# In memory, because every sign-in writes a row; WAL, so that an open read does not block a write.
ENV PUBLIC_URL=http://127.0.0.1:5000 ADMIN_PASSWORD=unset
CMD keystone-manage db_sync \
 && python -c "import sqlite3; sqlite3.connect('/dev/shm/db.sqlite').execute('PRAGMA journal_mode=WAL')" \
 && keystone-manage fernet_setup --keystone-user root --keystone-group root \
 && keystone-manage credential_setup --keystone-user root --keystone-group root \
 && keystone-manage bootstrap --bootstrap-password "$ADMIN_PASSWORD" --bootstrap-public-url "$PUBLIC_URL/v3" --bootstrap-region-id test \
 && exec gunicorn
