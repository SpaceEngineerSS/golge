% Inserted by paper/Makefile into a copy of AASTeX v7.0.2's aasjournalv7.1.bst
% (the copy is build/bst/aasjournalv7.1-golge.bst; the original is not changed).
% forward.pass leaves next.extra at "b" after the last entry, and reverse.pass
% starts from it, so the first entry it visits got a lone "a" suffix
% (for example 2010a with no 2010b). The entry that reverse.pass visits first
% has no entry after it: start it from an empty suffix.
FUNCTION {reset.next.extra}
{ "" 'next.extra :=
}

EXECUTE {reset.next.extra}

REVERSE {reverse.pass}
