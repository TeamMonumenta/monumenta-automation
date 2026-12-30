# Building images

Use the image build scripts in this directory

# Logging in to the docker registry

```
docker login docker.pkg.github.com
```

# Push

The build scripts push the image too, as `latest` and under a tag with its commit and date. To go back
to an older build, put its tag in the deployment.

# Kubernetes config for registry:

```
kubectl create secret docker-registry githubcred -n build --docker-server=docker.pkg.github.com --docker-username=monumenta --docker-password=<password>
```

# Changing the automation bot's config
```
cd secrets/build
kubectl create secret generic automation-bot-config -n build --from-file=config.yml
```
