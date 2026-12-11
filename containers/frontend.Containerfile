# The SPA as an OCI image — how a build crosses from CI to a host without being
# rebuilt there, and what makes "the frontend and the backend come from the same
# commit" a property of the tag rather than an assert on the deployer's working
# copy.
#
# Nothing in here runs. FROM scratch holds no shell, no libc and no entrypoint;
# the deploy creates a container purely as a handle and copies /spa out of it.
# Build context is the artifact the frontend job uploaded, so it contains the
# bundle and nothing else:
#   podman build -f containers/frontend.Containerfile -t fanfaron-frontend spa-build
FROM scratch
COPY . /spa
