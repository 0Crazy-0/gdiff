Name:           gdiff
Version:        2.1.0
Release:        1%{?dist}
Summary:        CLI tool to copy git diffs and a rule file to the clipboard

License:        MIT
URL:            https://github.com/0Crazy-0/gdiff
Source0:        %{url}/archive/refs/tags/v%{version}.tar.gz

BuildArch:      noarch
BuildRequires:  python3-devel
BuildRequires:  pyproject-rpm-macros
Requires:       git-core
Recommends:     wl-clipboard

%description
gdiff is an ultra-lightweight, 100% local, and free CLI tool that gathers
a git diff (staged changes or an existing commit), appends a customizable
instructions/rule file, and copies the combined output to your system
clipboard, so you can paste it into any LLM chat UI to get a perfect
conventional commit message.

%prep
%autosetup

%generate_buildrequires
%pyproject_buildrequires

%build
%pyproject_wheel

%install
%pyproject_install
%pyproject_save_files -l gdiff

%check
%pyproject_check_import

%files -f %{pyproject_files}
%doc README.md
%{_bindir}/gdiff

%changelog
* Sun Dec 20 2026 crazy <0crazy.dev@gmail.com> - 2.1.0-1
- Add per-project rule files and the gdiff project command
- Add -w / --with-message and -i / --info flags to copy a commit with its message
- Update docs, help text, and tests for the new features

* Fri Dec 04 2026 crazy <0crazy.dev@gmail.com> - 2.0.0-1
- Rewrite gdiff in Python and ship it as a regular Python package
- Remove the bash and PowerShell scripts

* Sat Nov 7 2026 crazy <0crazy.dev@gmail.com> - 1.3.0-1
- Add --commit / -c option to diff existing commits by position, hash or ref
- Add --message / -m and --info options to print commit messages
- Fix commit position lookup to count all commits following git log order

* Sat Sep 5 2026 crazy <0crazy.dev@gmail.com> - 1.2.0-1
- Add Windows config path support (APPDATA, GDIFF_CONFIG_HOME)
- Add PowerShell port and universal install script

* Sat Sep  5 2026 crazy <0crazy.dev@gmail.com> - 1.1.0-1
- Initial RPM packaging for Fedora
- Ship bash script and rule file (noarch)
