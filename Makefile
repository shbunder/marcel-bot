# Everything is started from here. EDITION=test chooses the test Marcel (src/editions/).
EDITION ?= family
ifeq ($(wildcard src/editions/$(EDITION).env),)
$(error EDITION is "$(EDITION)": there is no src/editions/$(EDITION).env)
endif
export EDITION

.PHONY: help check check-server check-apps install-server uninstall-server install-mac-app uninstall-mac-app install-iphone-app

help:  ## This list
	@grep -hE '^[a-z-]+:.*##' $(MAKEFILE_LIST) | sed -E 's/:.*## /\t/'

check: check-server check-apps  ## Every check. check-apps needs a Mac
check-server:  ## The checks of the server
	$(MAKE) -C src/server check
check-apps:  ## The checks of the apps, on a Mac
	$(MAKE) -C src/apps check
install-server:  ## Install the server on this computer [EDITION=test]
	$(MAKE) -C src/server install-service
uninstall-server:  ## Take the server away; its data stays [EDITION=test]
	$(MAKE) -C src/server uninstall-service
install-mac-app:  ## Install the Mac app on this Mac [EDITION=test]
	$(MAKE) -C src/apps install-mac
uninstall-mac-app:  ## Take the Mac app away [EDITION=test]
	$(MAKE) -C src/apps uninstall-mac
install-iphone-app:  ## Install the iPhone app on an iPhone this Mac can reach [EDITION=test]
	$(MAKE) -C src/apps install-iphone
