"""The way out to the internet for everything the app talks to: Supabase, Clerk, Telegram, YouTube titles."""
import certifi
import urllib3

# IPv4 only. Many home networks hand out IPv6 addresses that lead nowhere, and Python tries those first and waits a minute.
web = urllib3.PoolManager(source_address=("0.0.0.0", 0), ca_certs=certifi.where(), maxsize=8, retries=False)
Trouble = urllib3.exceptions.HTTPError
