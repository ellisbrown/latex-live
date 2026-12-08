# latex-workbench build config (LaTeX Workshop replacement); used by live.py.
# Manual use from a paper root:  latexmk -r ~/.local/share/latex-workbench/latexmkrc -pvc <doc>
#
# Builds into build/ in the paper root. live.py adds -jobname=<doc>-live, so
# TeX and bibtex never pick up stale <doc>.aux/.bbl left in the root by
# in-place builds (`make`). After each run, latex_report.py publishes <doc>.pdf
# to the paper root (successful runs only, atomic rename, so the viewer never
# reloads a half-written or broken file) and prints file:line diagnostics for
# the VS Code Problems panel.
#
# LATEX_WORKBENCH_EXEC (set by live.py) prefixes the TeX tools, e.g. with
# `podman exec` into a TeX Live 2024 container; latexmk itself stays on the host.

# A setting from live.py (LATEX_WORKBENCH_*), by its name if set, else by its name before 0.5.0 (LATEX_LIVE_*: a
# preview started before then reads this file again when it switches documents after an update).
my $setting = sub { my ($name) = @_; exists $ENV{"LATEX_WORKBENCH_$name"} ? $ENV{"LATEX_WORKBENCH_$name"} : $ENV{"LATEX_LIVE_$name"} };
# latex-workbench's folder, which holds latex_report.py: this file's, from latexmk's list of the rc files it read (this
# one last; followed through links), else LATEX_WORKBENCH_HOME.
require Cwd;
require File::Basename;
my $rc = @rc_files_read ? Cwd::abs_path($rc_files_read[-1]) : undef;
$rc = $rc && File::Basename::dirname($rc);
my $here = $rc && -e "$rc/latex_report.py" ? $rc : $setting->('HOME') || "$ENV{HOME}/.local/share/latex-workbench";
# Whether a preview from before 0.5.0 runs this latexmk: it reads the page layout under the name it had then.
my $before_050 = !exists $ENV{LATEX_WORKBENCH_PYTHON} && exists $ENV{LATEX_LIVE_PYTHON};

my $exec = $setting->('EXEC') // '';
my $build = $setting->('BUILD') || 'build';  # live.py --build-dir
# The Python that runs latex-workbench's helpers: live.py's own (LATEX_WORKBENCH_PYTHON), so that they run under the same
# interpreter, never through a launcher on the PATH that starts the real one as its child (such a launcher, signalled
# twice in a row as a stopped process group is, can hang forever in its own signal handler); python3 when run by hand.
my $python = $setting->('PYTHON') || 'python3';
(my $py = $python) =~ s/'/'\\''/g;
$py = "'$py'";  # (quoted for the shell commands below)

$pdf_mode = 1;
# -halt-on-error: stop at the first error (fast failure, no cascade of follow-on errors).
# Touching build/%R.building first lets the viewer show "building..." until latex_report.py
# writes build/%R.status.json at the end of the run; the run's first pass also writes build/%R.began, from which
# latex_report.py times the whole run (and empties it: a name that appears in build/ would put the warm standbys in doubt). After each successful pass, `--pass`
# publishes the PDF already, so the viewer need not wait for a second pass (bibtex, references).
# %P is the source with $pre_tex_code before it: once the preamble has run, it prints the page
# layout (live.py reads the text area and line spacing from the log, so the viewer needs no
# per-template constants).
$pre_tex_code = '\\def\\latexworkbenchlayout{\\typeout{latex-workbench layout:'
    . ' \\the\\paperwidth,\\the\\paperheight,\\the\\hoffset,\\the\\oddsidemargin,\\the\\voffset,\\the\\topmargin,'
    . '\\the\\headheight,\\the\\headsep,\\the\\textwidth,\\the\\textheight,\\the\\columnwidth,\\the\\baselineskip}}'
    . '\\ifdefined\\AddToHook\\AddToHook{begindocument/end}{\\latexworkbenchlayout}\\else\\AtBeginDocument{\\latexworkbenchlayout}\\fi';
$pre_tex_code =~ s/latex-workbench layout:/latex-live layout:/ if $before_050;  # (the name a preview before 0.5.0 reads)
# With LATEX_WORKBENCH_STANDBY_OWNER (live.py's pid; LATEX_WORKBENCH_STANDBY=0 turns it off), each pass goes through
# latex_workbench/standby.py, which runs it in a warm standby (a pdflatex that has read the preamble already)
# when it can, else as before, with the same arguments and $exec (which it reads from the environment).
my $pass = $setting->('STANDBY_OWNER') ? "$py -I '$here/latex_workbench/standby.py'" : $exec;
$pdflatex = "touch $build/%R.building; [ -s $build/%R.began ] || echo run > $build/%R.began; $pass pdflatex -synctex=1 -file-line-error -halt-on-error %O %P && $py '$here/latex_report.py' --pass %R";
# LATEX_WORKBENCH_TIMING=1 (live.py; latex_workbench/timing.py): note when each run and pass begins, when a pass's command
# returns and latexmk has read what it wrote, when the run ends, and when bibtex starts, in build/<job>.timing.
# The run's hooks (compile_begin, compile_end) need latexmk 4.88 or later; on an older latexmk (e.g. MacTeX's 4.86a
# or Linux distributions shipping 4.85), the first pass notes `run` before `pass` and latex_report.py notes `run-end`.
my $timing = ($setting->('TIMING') // '') eq '1';
require Time::HiRes;
our %hooks;
my $has_compile_begin = $timing && defined &add_hook && exists $hooks{compile_begin};
my $has_compile_end = $timing && defined &add_hook && exists $hooks{compile_end};
if ($timing && defined &add_hook) {
    for my $hook (['compile_begin', 'run'], ['before_xlatex', 'pass'], ['after_xlatex', 'pass-end'],
                  ['after_xlatex_analysis', 'analyzed'], ['compile_end', 'run-end']) {
        my ($stack, $event) = @$hook;
        next unless exists $hooks{$stack};
        add_hook($stack, sub {
            if (open(my $f, '>>', "$build/$jobname.timing")) {
                printf $f "%.6f run\n", Time::HiRes::time() if $event eq 'pass' && !$has_compile_begin && !-s "$build/$jobname.began";
                printf $f "%.6f %s\n", Time::HiRes::time(), $event;
                close $f;
            }
            return 0;
        });
    }
}
# Before each pass of live.py's build: copy the files of the main build that the notes-free pass reads (SEED_EXTS in
# latex_report.py) as this pass is about to read them, and start latex_report.py --early beside the pass, which runs
# the notes-free pass from them; the end-of-run report keeps it if the run ends with those files (see EARLY there).
# (Detached, as latex_report.py starts the notes-free pass: latexmk doesn't wait for it.)
if ($setting->('DOC') && defined &add_hook) {
    require File::Copy;
    require POSIX;
    add_hook('before_xlatex', sub {
        my $doc = $setting->('DOC');
        my $began = int(Time::HiRes::time() * 1e6);
        my $seed = "seed-$began-$$";
        mkdir "$build/clean-early";
        mkdir "$build/clean-early/$seed" or return 0;
        for my $ext ('.aux', '.bbl', '.brf', '.out', '.toc') {
            File::Copy::copy("$build/$jobname$ext", "$build/clean-early/$seed/$doc-clean$ext") if -e "$build/$jobname$ext";
        }
        my $owner = $$;
        my $pid = fork();
        if (defined $pid && $pid == 0) {  # (the grandchild leads a process group of its own: stop_early signals it by pid)
            POSIX::_exit(0) if fork();
            POSIX::setsid();
            open(STDIN, '<', '/dev/null'); open(STDOUT, '>', '/dev/null'); open(STDERR, '>', '/dev/null');
            exec($python, "$here/latex_report.py", '--early', $jobname, $doc, $seed, $began, $owner) or POSIX::_exit(1);
        }
        waitpid($pid, 0) if $pid;
        return 0;
    });
}
require File::Spec;  # (bibtex runs in the build folder: an absolute path)
$bibtex = ($timing ? "perl -MTime::HiRes=time -e 'printf qq(%.6f bibtex\\n), time' >> '" . File::Spec->rel2abs($build) . "/'%R.timing; " : '')
    . "$exec bibtex %O %S";
$out_dir = $build;
$view = 'none';     # live.py's viewer reloads itself when the PDF changes
$sleep_time = 0.25; # watch poll interval (s; latexmk 4.x takes fractions)
$silent = 1;        # keep the terminal readable; full log is in build/<doc>.log

# Watch-mode hooks; latexmk expands %R to the root name. $warning_cmd fires
# instead of $success_cmd when refs/citations are undefined.
my $run_end_arg = ($timing && !$has_compile_end) ? ' --run-end' : '';
$success_cmd = "$py '$here/latex_report.py' %R ok$run_end_arg";
$warning_cmd = $success_cmd;
$failure_cmd = "$py '$here/latex_report.py' %R fail$run_end_arg";
