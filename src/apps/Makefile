# The apps: the Swift packages both share, the iPhone app (ios/) and the Mac app (mac/). Started from the top Makefile.
# Needs a Mac with Xcode. See README.md.

.PHONY: check install-mac uninstall-mac install-iphone

# Every check of the apps: the iPhone app's and the Mac app's. The iPhone's tests run in a simulator, which you
# choose first: ios/README.md, "The simulator".
check:
	$(MAKE) -C ios check
	$(MAKE) -C mac check

# The Mac app in Applications, and out of it again (mac/README.md, "Installing").
install-mac:
	@$(MAKE) --no-print-directory -C mac install
uninstall-mac:
	@$(MAKE) --no-print-directory -C mac uninstall

install-iphone:
	@echo 'Putting the app on an iPhone is not built yet: it is part of step 3 of docs/plan.md.' >&2; exit 1
