# The Mac app. Run on a Mac with Xcode: `make -C src/apps/mac check` from the repo root.
#
# The app is built with `xcodebuild -target`, as the iPhone app is (../ios/Makefile says why). The window's tests need
# no simulator: they run on this Mac, with `swift test`.

DEVELOPER_DIR ?= /Applications/Xcode.app/Contents/Developer
export DEVELOPER_DIR

BUILD := $(CURDIR)/.build
ARCH  := $(shell uname -m)
# Which Marcel: the real one, or the test Marcel beside it with `EDITION=test` (README.md, "The two editions"). The
# app's name, id, link scheme, icon and server come from src/editions/$(EDITION).env and from nowhere else.
EDITION ?= family
EDITIONS := $(abspath $(CURDIR)/../../editions)
ifeq ($(wildcard $(EDITIONS)/$(EDITION).env),)
$(error EDITION is "$(EDITION)": there is no src/editions/$(EDITION).env)
endif
include $(EDITIONS)/$(EDITION).env
EDITION_SETTINGS := $(BUILD)/edition-$(EDITION).xcconfig
XCODE_OUT := $(BUILD)/xcode-$(EDITION)
# Debug to try and to check, Release to install.
CONFIGURATION ?= Debug
APP_PATH := $(XCODE_OUT)/$(CONFIGURATION)/$(MARCEL_APP_NAME).app
# What the app was built from, shown under "This Mac".
BUILT_FROM := $(shell git rev-parse --short HEAD 2>/dev/null)

.PHONY: check app app-family app-test strings test test-scripts record run install uninstall icons clean

check: app-family app-test strings test-scripts test

# Both editions, whichever EDITION is given: a change that breaks the build of one is seen here.
app-family:
	@$(MAKE) --no-print-directory app EDITION=family
app-test:
	@$(MAKE) --no-print-directory app EDITION=test

# The app and its packages. Signed for this Mac only ("-"): it needs no Apple account. What the link brings from outside
# (../MarcelLink/README.md) is built at the versions written beside the project, and at no other.
app:
	@python3 ../scripts/edition.py xcconfig $(EDITION) $(EDITION_SETTINGS)
	xcodebuild build -quiet -project MarcelMac.xcodeproj -target MarcelMac -configuration $(CONFIGURATION) \
	  -disableAutomaticPackageResolution \
	  -xcconfig $(EDITION_SETTINGS) SYMROOT=$(XCODE_OUT) ARCHS=$(ARCH) MARCEL_BUILT_FROM=$(BUILT_FROM) \
	  SWIFT_ENABLE_EXPLICIT_MODULES=NO COMPILER_INDEX_STORE_ENABLE=NO

# Every text the window shows has Dutch. Reads what the compiler marked in the last `make app`, so it runs after it.
strings:
	@python3 ../ios/scripts/strings.py --mac

# The window's tests: what it remembers, and its pictures in light and dark. And the link's (../MarcelLink): what a
# lent folder gives and refuses, and the link itself against a server the test plays. Both run on this Mac.
test:
	@echo "== MarcelWindow"
	@swift test --quiet --package-path Window --scratch-path $(BUILD)/spm/MarcelWindow
	@echo "== MarcelLink"
	@swift test --quiet --package-path ../MarcelLink --scratch-path $(BUILD)/spm/MarcelLink

# The tests of the install script. They touch no real Applications folder.
test-scripts:
	@echo "== scripts"
	@cd scripts && python3 -m unittest --quiet test_install test_project

# Record the window's pictures again after a deliberate change to how it looks, then check them. The recording run
# fails by design. Look at the new PNGs before committing them.
record:
	-@MARCELWINDOW_RECORD=1 $(MAKE) --no-print-directory test
	@$(MAKE) --no-print-directory test

# Try the app from where it was built, without installing it. `ARGS=-MarcelDemo` starts with a made-up conversation.
run: app
	@open -n "$(APP_PATH)" --args $(ARGS)

# Put the app in Applications, or take it away (scripts/install.py). Started by `make install-mac-app`.
install:
	@python3 scripts/install.py ask $(EDITION)
	@$(MAKE) --no-print-directory app CONFIGURATION=Release
	@python3 scripts/install.py install --asked "$(XCODE_OUT)/Release/$(MARCEL_APP_NAME).app" $(EDITION)

uninstall:
	@python3 scripts/install.py uninstall $(EDITION)

# The Mac icons, made from the iPhone's (scripts/icon.swift). Only after an icon changed; the result is kept in git.
icons:
	@for icon in family test; do \
	  swift scripts/icon.swift ../ios/Marcel/App/AppIcon/Icon-$$icon-1024.png App/Icon-$$icon.icns || exit 1; done

clean:
	rm -rf $(BUILD)
