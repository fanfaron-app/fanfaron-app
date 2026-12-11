%% The eight parts of a tune, one book each, so each part is its own PDF.
%%
%% A tune file, written by build.py, sets `slug', `tuneTitle', `tuneComposer', `tuneTempo' and the
%% music in concert pitch: `harmonies', `melody', `backingHigh', `backingLow',
%% `bass' and `groove'. It then includes this file.

\version "2.26.0"

#(set-default-paper-size "a4")
#(set-global-staff-size 26)

\paper {
  print-page-number = ##f
  tagline = ##f
  top-margin = 14\mm
  bottom-margin = 14\mm
  left-margin = 16\mm
  right-margin = 16\mm
  markup-system-spacing.basic-distance = 14
  system-system-spacing.basic-distance = 14
}

\layout {
  \context { \Score \override BarNumber.break-visibility = ##(#f #f #t) }
}

tuneHeader = \header {
  title = \tuneTitle
  composer = \tuneComposer
  tagline = ##f
}

concertStaff =
#(define-music-function (clef notes) (string? ly:music?)
   #{
     <<
       \new ChordNames \harmonies
       \new Staff { \clef #clef \tuneTempo #notes }
     >>
   #})

\book {
  \bookOutputName #(string-append slug "-trumpet")
  \tuneHeader
  \header { instrument = "Trumpet in B♭" }
  \score { \transpose bes c' \concertStaff "treble" \melody \layout { } }
}

\book {
  \bookOutputName #(string-append slug "-clarinet")
  \tuneHeader
  \header { instrument = "Clarinet in B♭" }
  \score { \transpose bes c' \concertStaff "treble" \melody \layout { } }
}

\book {
  \bookOutputName #(string-append slug "-alto-sax")
  \tuneHeader
  \header { instrument = "Alto saxophone in E♭" }
  \score { \transpose ees c' \concertStaff "treble" \melody \layout { } }
}

\book {
  \bookOutputName #(string-append slug "-tenor-sax")
  \tuneHeader
  \header { instrument = "Tenor saxophone in B♭" }
  \score { \transpose bes, c' \concertStaff "treble" \backingHigh \layout { } }
}

\book {
  \bookOutputName #(string-append slug "-trombone")
  \tuneHeader
  \header { instrument = "Trombone" }
  \score { \concertStaff "bass" \backingLow \layout { } }
}

\book {
  \bookOutputName #(string-append slug "-euphonium")
  \tuneHeader
  \header { instrument = "Euphonium" }
  % The bass line an octave up, over the sousaphone.
  \score { \concertStaff "bass" { \transpose c c' \bass } \layout { } }
}

\book {
  \bookOutputName #(string-append slug "-sousaphone")
  \tuneHeader
  \header { instrument = "Sousaphone" }
  \score { \concertStaff "bass" \bass \layout { } }
}

\book {
  \bookOutputName #(string-append slug "-drums")
  \tuneHeader
  \header { instrument = "Drums" }
  \score { \new DrumStaff { \tuneTempo \groove } \layout { } }
}

\book {
  \bookOutputName #(string-append slug "-band")
  \score {
    <<
      \new Staff \with { midiInstrument = "trumpet" } { \tuneTempo \melody }
      \new Staff \with { midiInstrument = "tenor sax" } \backingHigh
      \new Staff \with { midiInstrument = "trombone" } \backingLow
      \new Staff \with { midiInstrument = "tuba" } \bass
      \new DrumStaff \groove
    >>
    \midi { }
  }
}
