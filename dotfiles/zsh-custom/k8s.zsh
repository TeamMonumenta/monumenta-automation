# kubectl shortcuts for the cluster. Loaded by oh-my-zsh from ZSH_CUSTOM.

alias k=kubectl
(( $+commands[kubectl] )) && source <(kubectl completion zsh)

_k_usage() {
	echo "Usage: $1 <namespace> <name>" >&2
	return 1
}

# Scale a deployment to 0 and back to 1
krestart() {
	[[ -n "$2" ]] || { _k_usage krestart; return; }
	kubectl scale -n "$1" "deployment.apps/$2" --replicas 0
	sleep 10
	kubectl scale -n "$1" "deployment.apps/$2" --replicas 1
}

kstop() {
	[[ -n "$2" ]] || { _k_usage kstop; return; }
	kubectl scale -n "$1" "deployment.apps/$2" --replicas 0
}

kstart() {
	[[ -n "$2" ]] || { _k_usage kstart; return; }
	kubectl scale -n "$1" "deployment.apps/$2" --replicas 1
}

klist() {
	[[ -n "$1" ]] || { echo "Usage: klist <namespace>" >&2; return 1; }
	kubectl get pods -o wide -n "$1"
	kubectl get deployments -n "$1"
	kubectl get statefulsets -n "$1"
}

# klogs <namespace> <name> [kubectl logs options...]
klogs() {
	[[ -n "$2" ]] || { _k_usage klogs; return; }
	local ns=$1 name=$2
	shift 2
	kubectl logs -n "$ns" "deployment.apps/$name" "$@"
}

# kexec <namespace> <name> <command...>
kexec() {
	[[ -n "$2" ]] || { _k_usage kexec; return; }
	local ns=$1 name=$2
	shift 2
	kubectl exec -n "$ns" -it "deployment.apps/$name" -- "$@"
}

kattach() {
	[[ -n "$2" ]] || { _k_usage kattach; return; }
	echo
	echo "CONTROL+C TO DETACH"
	echo
	kubectl attach -n "$1" -it "deployment.apps/$2" --detach-keys='ctrl-c'
}

kdescribe() {
	[[ -n "$2" ]] || { _k_usage kdescribe; return; }
	kubectl describe -n "$1" "deployment.apps/$2"
}

# setup_cexec [node]: defines cexec (run a command in that node's Cilium agent) and cdbg (configure
# the node's host endpoint). The node defaults to monumenta-17.
setup_cexec() {
	local node=${1:-monumenta-17}
	local pod=$(kubectl -n kube-system get pods -l k8s-app=cilium \
		-o jsonpath="{.items[?(@.spec.nodeName=='$node')].metadata.name}")
	alias cexec="kubectl -n kube-system exec $pod --"
	local host_ep=$(kubectl -n kube-system exec "$pod" -- cilium-dbg endpoint list -o jsonpath='{[?(@.status.identity.id==1)].id}')
	alias cdbg="cexec cilium-dbg endpoint config $host_ep"
}
