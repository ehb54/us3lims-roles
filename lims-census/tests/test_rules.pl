#!/usr/bin/env perl
#
# test_rules.pl: check census_rules.json patterns against example texts.
# Text is normalized the way lims_census.php normalizes it (norm_text),
# and every class's patterns are joined into one case-insensitive alternation,
# as compile_alternation() does. Perl and PCRE agree on the constructs used.
#
# usage: test_rules.pl rules.json examples.tsv
#
use strict;
use warnings;
use JSON::PP;

my ( $rules_file, $ex_file ) = @ARGV;
die "usage: $0 rules.json examples.tsv\n" unless $rules_file && $ex_file;

open my $fh, '<', $rules_file or die "cannot read $rules_file: $!\n";
my $rules = do { local $/; decode_json( <$fh> ) };
close $fh;

my %re;
for my $c ( @{ $rules->{ classes } } ) {
    my $alt = join '|', map { "(?:$_)" } @{ $c->{ patterns } };
    $re{ $c->{ id } } = { re => qr/$alt/i, fields => { map { $_ => 1 } @{ $c->{ fields } } } };
}
my $mix = join '|', map { "(?:$_)" } @{ $rules->{ mixture_patterns } };
$mix = qr/$mix/i;

sub norm {
    my ( $s ) = @_;
    $s =~ s{[_./\\]+}{ }g;
    $s =~ s/\s+/ /g;
    $s =~ s/^ | $//g;
    return $s;
}

my ( $pass, $fail ) = ( 0, 0 );
open my $ex, '<', $ex_file or die "cannot read $ex_file: $!\n";
while ( my $line = <$ex> ) {
    chomp $line;
    next if $line =~ /^#/ || $line eq '';
    my ( $group, $text, $must, $mustnot ) = split /\t/, $line;
    my $t = norm( $text );
    my %got;
    if ( $group eq 'mixture' ) {
        $got{ mixture } = 1 if $t =~ $mix;
    } else {
        for my $id ( keys %re ) {
            $got{ $id } = 1 if $re{ $id }{ fields }{ $group } && $t =~ $re{ $id }{ re };
        }
    }
    my @bad;
    for my $id ( grep { $_ ne '-' } split /,/, $must ) {
        push @bad, "missing $id" unless $got{ $id };
    }
    for my $id ( grep { $_ ne '-' } split /,/, $mustnot ) {
        push @bad, "unwanted $id" if $got{ $id };
    }
    if ( @bad ) {
        $fail++;
        printf "FAIL %-8s %-40s got [%s]: %s\n", $group, $text, join( ',', sort keys %got ), join( '; ', @bad );
    } else {
        $pass++;
    }
}
print "$pass passed, $fail failed\n";
exit( $fail ? 1 : 0 );
