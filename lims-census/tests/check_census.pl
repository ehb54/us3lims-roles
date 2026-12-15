#!/usr/bin/env perl
#
# check_census.pl: compare each database in a census JSON with the expected
# counts for synthetic_data.sql. Every key in the expected file must match.
#
# usage: check_census.pl census.json expected_census.json n_databases
#
use strict;
use warnings;
use JSON::PP;

my ( $census_file, $expected_file, $ndb ) = @ARGV;
die "usage: $0 census.json expected.json n_databases\n" unless defined $ndb;

sub load { my ( $f ) = @_; open my $fh, '<', $f or die "cannot read $f: $!\n"; local $/; my $j = decode_json( <$fh> ); close $fh; return $j; }
my $census   = load( $census_file );
my $expected = load( $expected_file );

my @fail;
push @fail, sprintf( "expected %d databases, found %d", $ndb, scalar @{ $census->{ databases } } ) if @{ $census->{ databases } } != $ndb;

sub cmp_tree {
    my ( $path, $want, $got ) = @_;
    if ( ref $want eq 'HASH' ) {
        if ( ref $got ne 'HASH' ) { push @fail, "$path: expected an object, got " . ( defined $got ? ( ref $got || $got ) : 'nothing' ); return; }
        cmp_tree( "$path.$_", $want->{ $_ }, $got->{ $_ } ) for sort keys %$want;
        if ( $path =~ /_by_|best_rmsd|models_flags|models_on_|first_last|classes\.\w+\.datasets_by/ ) {   # maps must not carry extra keys
            for my $k ( sort keys %$got ) { push @fail, "$path: unexpected key '$k' = " . encode_json( [ $got->{ $k } ] ) unless exists $want->{ $k }; }
        }
        return;
    }
    if ( $want !~ /^-?\d+(\.\d+)?$/ ) {    # strings such as a first or last month
        push @fail, "$path: expected '$want', got " . ( defined $got ? "'$got'" : 'nothing' ) unless defined $got && $got eq $want;
        return;
    }
    my $g = defined $got ? $got : 0;    # a class count of 0 may be absent
    push @fail, "$path: expected $want, got " . ( defined $got ? $got : 'nothing' ) if abs( $want - $g ) > 1e-6;
}

for my $d ( @{ $census->{ databases } } ) {
    cmp_tree( $d->{ db }, $expected->{ counts }, $d->{ counts } );
    push @fail, "$d->{db}: sketch has " . scalar( @{ $d->{ sketch } } ) . " values, expected 18" if @{ $d->{ sketch } } != 18;
}
if ( @fail ) {
    print "FAIL $_\n" for @fail;
    print scalar( @fail ) . " mismatches\n";
    exit 1;
}
print "census matches expected counts for $ndb databases\n";
