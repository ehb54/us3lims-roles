# LIMS system administrators

The server play validates `lims_admin_public_keys` before provisioning.
Supply a nonempty mapping of Linux login names to individual OpenSSH public
keys through encrypted site variables. Keep private keys off the target.
The dedicated installer requires this input. The legacy command uses its
existing users and bundled public keys when no mapping is supplied.

The role adds the initial accounts to wheel without replacing other group
memberships. The selected VNC role completes registration and marks the
operation finished. A pending first installation retries with the same
inputs. On installed sites, manage subsequent account changes explicitly.
