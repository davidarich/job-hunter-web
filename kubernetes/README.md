# Kubernetes

Manifests to run Job Tracker in a Kubernetes cluster, applied with
[Kustomize](https://kustomize.io/) (built into `kubectl`). The web app, the
JSON API and the MCP server each run as a Deployment, sharing a PostgreSQL
database.

| File                      | What it is                                                                                            |
| ------------------------- | ----------------------------------------------------------------------------------------------------- |
| `kustomization.yaml`      | Images and tags, settings (a ConfigMap) and the components to use: **edit this**                      |
| `namespace.yaml`          | The `job-hunter-web` namespace, enforcing the `restricted` Pod Security Standard                         |
| `serviceaccount.yaml`     | The pods' service account, with no Kubernetes API access                                              |
| `migrate-job.yaml`        | A Job that applies database migrations for each release                                               |
| `web.yaml`                | The site (and API): Deployment, Service, HorizontalPodAutoscaler and PodDisruptionBudget              |
| `api.yaml`                | The API on its own, which the ingress sends `/api/` to: the same four                                 |
| `mcp.yaml`                | The MCP server: the same four                                                                         |
| `uploads-pvc.yaml`        | The volume for uploaded files, used by the web pods                                                   |
| `ingress.yaml`            | HTTPS for the site and the MCP server, on two hostnames                                               |
| `network-policy.yaml`     | Denies connections into the namespace except to the app's HTTP ports                                  |
| `components/secrets-env/` | The `job-hunter-web-secrets` Secret, generated from `secrets.env` (not committed; see the example)       |
| `components/postgres/`    | Optional: PostgreSQL in the cluster (a StatefulSet), when there's no managed database                 |
| `components/s3/`          | Optional: keep uploads in S3-compatible storage instead of on the volume                              |
| `components/seaweedfs/`   | Optional: S3-compatible storage in the cluster ([SeaweedFS](https://github.com/seaweedfs/seaweedfs))  |

## What you need

- **The three images**, built from the repository's Dockerfile and pushed to a
  registry the cluster can pull from. They must be the same version:

  ```powershell
  $tag = "1.0.0"
  docker build --target web -t registry.example.com/job-hunter-web:$tag .
  docker build --target api -t registry.example.com/job-hunter-web-api:$tag .
  docker build --target mcp -t registry.example.com/job-hunter-web-mcp:$tag .
  docker push registry.example.com/job-hunter-web:$tag
  docker push registry.example.com/job-hunter-web-api:$tag
  docker push registry.example.com/job-hunter-web-mcp:$tag
  ```

- **PostgreSQL**: a managed database, or `components/postgres`. SQLite won't
  work, since the pods run on several nodes.
- **A ReadWriteMany storage class** for uploads, since every web replica mounts
  them (see `uploads-pvc.yaml` for running one web replica instead). Not needed
  with [uploads in S3](#uploads-in-s3).
- **An ingress controller** that terminates TLS, and a certificate (e.g. from
  cert-manager) in the `job-hunter-web-tls` secret.
- **metrics-server**, for the autoscalers.

## Deploying

1. In `kustomization.yaml`, uncomment `images:` and set the images' registry
   and tag, and set the hostnames in the ConfigMap. Use the same hostnames in
   `ingress.yaml`.
2. Create the secrets, and uncomment `components/secrets-env` in
   `kustomization.yaml`:

   ```powershell
   Copy-Item kubernetes/components/secrets-env/secrets.env.example kubernetes/components/secrets-env/secrets.env
   # then fill in kubernetes/components/secrets-env/secrets.env
   ```

   To run PostgreSQL in the cluster, also uncomment `components/postgres` and
   use the in-cluster `DJANGO_DATABASE_URL` from the example.
3. Check what will be applied, then apply it:

   ```powershell
   kubectl kustomize kubernetes/
   kubectl apply -k kubernetes/
   kubectl -n job-hunter-web rollout status deployment/job-hunter-web-web
   ```

4. Create your account:

   ```powershell
   kubectl -n job-hunter-web exec -it deployment/job-hunter-web-web -- python manage.py createsuperuser
   ```

### Upgrading

Push the new images, set the new tag in `kustomization.yaml`, and replace the
migrate Job (its pod template can't be changed in place):

```powershell
kubectl -n job-hunter-web delete job job-hunter-web-migrate --ignore-not-found
kubectl apply -k kubernetes/
```

New pods wait in their `wait-for-migrations` init container until the Job has
applied the release's migrations, then replace the old pods one at a time. Old
pods keep serving meanwhile, so a release's migrations must work with the
previous release's code (add columns before using them, remove them a release
later).

## As a base for an overlay

For GitOps (e.g. Argo CD), use this folder as a remote Kustomize base, pinned
to a commit, and keep your own settings in an overlay:

```yaml
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
resources:
  - https://github.com/davidarich/application-tracker//kubernetes?ref=<commit>
images:
  - name: job-hunter-web
    newName: registry.example.com/job-hunter-web
    newTag: <tag>
  # ... job-hunter-web-api and job-hunter-web-mcp, the same tag
configMapGenerator:
  - name: job-hunter-web-config
    behavior: merge
    literals:
      - DJANGO_ALLOWED_HOSTS=tracker.example.org,mcp.tracker.example.org,localhost
      # ... and the other hostname settings
```

The base generates no Secret: provide `job-hunter-web-secrets` with
`DJANGO_SECRET_KEY` and `DJANGO_DATABASE_URL` (e.g. a sealed or external
secret), and patch the Ingress hosts, the uploads volume and the replicas as
needed. The migrate Job's pod template can't be changed, so a GitOps tool must
replace it for each release (with Argo CD, make it a sync hook).

## How it's set up

- **Migrations** run once per release in the Job, not in every web pod (the
  image's own command runs them, and replicas starting together would race).
  Every Deployment's init container waits for `migrate --check` to pass.
- **Rolling updates** add one new pod at a time and remove an old one only once
  the new one is ready (`maxUnavailable: 0`). On shutdown, pods wait 5 seconds
  for the ingress to stop sending requests, then finish the ones in progress.
- **Probes:** a startup probe allows 60 seconds to start; readiness takes a
  pod out of the Service while it can't answer; liveness restarts a stuck one.
  They call `/login/` (web), `/api/v1/openapi.json` (api) and `/healthz` (mcp),
  with `Host: localhost`, which is in `DJANGO_ALLOWED_HOSTS`.
- **Scaling and availability:** each Deployment runs 2 or more replicas, scaled
  on CPU, spread across zones and nodes, and a PodDisruptionBudget lets node
  drains take only one at a time.
- **Security:** the containers run as the image's unprivileged user (uid 1000)
  with a read-only root filesystem (`/tmp` is a scratch volume), no Linux
  capabilities, no privilege escalation, the default seccomp profile, and no
  service account token.
- **Resources:** each container requests CPU and memory and has a memory
  limit, but no CPU limit, so it can use spare CPU without being throttled.
- **Configuration:** settings are a generated ConfigMap and the secrets a
  generated Secret. Their names carry a hash of their contents, so changing a
  value rolls out the pods that use it.
- **HTTPS:** the ingress terminates TLS. `DJANGO_BEHIND_HTTPS_PROXY=1` makes
  Django trust its `X-Forwarded-Proto` header (needed for CSRF checks on
  form posts) and send cookies over HTTPS only, and
  `DJANGO_TRUSTED_PROXY_COUNT=1` reads client addresses for the OAuth rate
  limits from `X-Forwarded-For`. Raise the count for each further proxy or load
  balancer that adds to that header.

## Uploads in S3

For SeaweedFS in the cluster, set the two `DJANGO_S3_*` keys in `secrets.env`
and enable `components/seaweedfs` and `components/s3`. For another S3 service,
enable only `components/s3`, and set its endpoint and bucket there.

To move an installation that has files on the volume, copy them while the pods
still mount it:

1. Enable `components/seaweedfs` only (skip this for another service) and apply.
2. Copy the files, giving the command the settings the app will use (the keys
   come from the Secret, which the pods already have):

   ```powershell
   kubectl -n job-hunter-web exec deployment/job-hunter-web-web -- env DJANGO_S3_BUCKET=job-hunter-web DJANGO_S3_ENDPOINT_URL=http://job-hunter-web-seaweedfs:8333 python manage.py migrate_uploads
   ```

3. Run it again just before switching, to catch new uploads, then enable
   `components/s3` and apply.

`kubectl apply` leaves the old `job-hunter-web-uploads` claim in the cluster:
delete it once you've checked the files. A GitOps tool that prunes would delete
it on switching, so turn pruning off for it until then.

## Backups

Back up the database (as in the main README's
[PostgreSQL in production](../README.md#in-production)) and the uploads
volume (or the S3 bucket, or SeaweedFS's volume), e.g. with your storage's
snapshots or Velero. With
`components/postgres`:

```powershell
kubectl -n job-hunter-web exec job-hunter-web-postgres-0 -- pg_dump --format=custom --username=job_hunter_web job_hunter_web > job_hunter_web.dump
```
