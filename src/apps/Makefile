# The apps: the Swift packages both share, the iPhone app (ios/) and the Mac app (mac/). Started from the top Makefile.
# Needs a Mac with Xcode. See README.md.

.PHONY: check install-mac uninstall-mac

# Every check of the apps. It runs tests in a simulator, which you choose first: ios/README.md, "The simulator".
check:
	$(MAKE) -C ios check

install-mac uninstall-mac:
	@echo 'There is no Mac app yet: it is step 2 of docs/plan.md.' >&2; exit 1
