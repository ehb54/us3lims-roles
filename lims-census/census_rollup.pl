#!/usr/bin/env perl
#
# census_rollup.pl
#
# Merge lims_census.php outputs (one JSON per host) into Markdown tables.
# Input holds counts only; so does the output.
# Counts from 1 to 9 print as "<10" unless --no-suppress is given.
# v2 adds a section on AAV, multi-wavelength SV and ABDE. v3 adds the
# ABDE range: buoyancy-typed experiments, plus velocity-typed experiments with
# gradient evidence (tickets #133, #413). v4 adds GMP reports and
# e-signature sets by year; v5 adds completed sets from the history table.
# It also reads older files; the tables they lack are then empty.
#
# usage: census_rollup.pl [--no-suppress] [--exclude host:db ...] census1.json [census2.json ...]
#
use strict;
use warnings;
use JSON::PP;

my $suppress = 1;
my %exclude;
my @files;
while ( @ARGV ) {
    my $a = shift @ARGV;
    if    ( $a eq '--no-suppress' ) { $suppress = 0; }
    elsif ( $a eq '--exclude' )     { my $x = shift @ARGV // die "--exclude needs host:db\n"; $exclude{ $x } = 1; }
    elsif ( $a eq '--help' || $a =~ /^-/ ) { usage(); }
    else                            { push @files, $a; }
}
usage() unless @files;

sub usage {
    print "usage: $0 [--no-suppress] [--exclude host:db ...] census1.json [census2.json ...]\n";
    exit 1;
}

# ------------------------------------------------------------------ load

my @dbs;           # { host, db, name_hash, sketch, c }
my %hosts;         # host => { rules, version, collected, n }
my %rules_seen;
for my $f ( @files ) {
    open my $fh, '<', $f or die "cannot read $f: $!\n";
    local $/;
    my $j = decode_json( <$fh> );
    close $fh;
    die "$f is not a census file\n" unless ref $j eq 'HASH' && $j->{ census_version } && ref $j->{ databases } eq 'ARRAY';
    my $h = $j->{ host };
    die "host '$h' appears in more than one file\n" if $hosts{ $h };
    $hosts{ $h } = { collected => $j->{ collected_utc }, rules => $j->{ rules_version }, n => 0 };
    $rules_seen{ $j->{ rules_sha256 } } = 1;
    for my $d ( @{ $j->{ databases } } ) {
        next if $exclude{ "$h:$d->{db}" };
        next if $d->{ counts }{ skipped };
        push @dbs, { host => $h, db => $d->{ db }, name_hash => $d->{ name_hash }, sketch => $d->{ sketch } // [], c => $d->{ counts } };
        $hosts{ $h }{ n }++;
    }
}
die "the files were made with different rules files; rerun them with one rules file\n" if keys %rules_seen > 1;

# ------------------------------------------------------------------ helpers

sub fmt {
    my ( $v ) = @_;
    return '0' if !defined $v || $v == 0;
    return '<10' if $suppress && $v > 0 && $v < 10;
    my $s = sprintf( '%.0f', $v );
    1 while $s =~ s/^(\d+)(\d{3})/$1,$2/;
    return $s;
}

sub sum_key {    # sum a scalar count over a set of dbs
    my ( $list, $key ) = @_;
    my $t = 0;
    $t += ( $_->{ c }{ $key } // 0 ) for @$list;
    return $t;
}

sub as_hash {   # PHP encodes an empty map, or one keyed only by 0, as a JSON list
    my ( $x ) = @_;
    return undef unless defined $x;
    return { map { $_ => $x->[ $_ ] } 0 .. $#$x } if ref $x eq q(ARRAY);
    return $x;
}

sub sum_hash {   # sum a { key => count } map over a set of dbs
    my ( $list, $key ) = @_;
    my %t;
    for my $d ( @$list ) {
        my $h = as_hash( $d->{ c }{ $key } ) or next;
        $t{ $_ } += $h->{ $_ } for keys %$h;
    }
    return \%t;
}

sub table {
    my ( $head, @rows ) = @_;
    my $s = '| ' . join( ' | ', @$head ) . " |\n|" . join( '|', map { '---' } @$head ) . "|\n";
    $s .= '| ' . join( ' | ', @$_ ) . " |\n" for @rows;
    return $s . "\n";
}

sub year_span {
    my ( $list ) = @_;
    my $y = sum_hash( $list, 'experiments_by_year' );
    my @ys = sort { $a <=> $b } grep { /^\d{4}$/ && $_ >= 1990 } keys %$y;
    return @ys ? "$ys[0]-$ys[-1]" : '-';
}

# ------------------------------------------------------------------ 1. hosts

my $out = "# LIMS census rollup\n\n";
$out .= "Files: " . scalar( @files ) . ". Databases counted: " . scalar( @dbs ) . ". ";
$out .= $suppress ? "Counts from 1 to 9 are shown as <10.\n\n" : "No small-cell suppression.\n\n";

my @hrows;
for my $h ( sort keys %hosts ) {
    my @l = grep { $_->{ host } eq $h } @dbs;
    push @hrows, [ $h, scalar( @l ), year_span( \@l ), fmt( sum_key( \@l, 'experiments' ) ), fmt( sum_key( \@l, 'datasets' ) ),
                   fmt( sum_key( \@l, 'cell_channels' ) ), fmt( sum_key( \@l, 'datasets_with_model' ) ), fmt( sum_key( \@l, 'datasets_with_mc_model' ) ),
                   fmt( sum_key( \@l, 'models' ) ), fmt( sum_key( \@l, 'hpc_cpu_hours' ) ), $hosts{ $h }{ collected } ];
}
push @hrows, [ '**all**', scalar( @dbs ), year_span( \@dbs ), map( { '**' . fmt( sum_key( \@dbs, $_ ) ) . '**' } qw( experiments datasets cell_channels datasets_with_model datasets_with_mc_model models hpc_cpu_hours ) ), '' ];
$out .= "## Hosts\n\n" . table( [ 'host', 'databases', 'years', 'experiments', 'datasets (triples)', 'cell-channels', 'datasets with a model', 'with a Monte Carlo model', 'models', 'HPC CPU hours', 'collected (UTC)' ], @hrows );

# ------------------------------------------------------------------ 2. application classes

my %label = (
    aav => 'AAV and gene-therapy capsids', lnp => 'Lipid nanoparticles, liposomes', density_matching => 'Density matching (D2O, H2-18O)',
    density_gradient => 'Density gradient / buoyant density (ABDE, CsCl)', mab => 'Antibodies (mAb, bispecific, ADC)', silica => 'Silica',
    cellulose => 'Cellulose', carbohydrate => 'Other carbohydrates', polymer => 'Synthetic polymers', small_molecule => 'Small molecules',
    nucleic_acid => 'Nucleic acids', virus_vlp => 'Other viruses, VLPs', inorganic_np => 'Inorganic nanoparticles', membrane => 'Membrane proteins, detergents',
    mwl => 'Multi-wavelength (any)', mwl_interaction => 'Multi-wavelength with 2+ components', standard_control => 'Standards, controls, test runs',
    protein_other => 'Other proteins (no application class)', unclassified => 'Unclassified',
);
my @order = qw( aav lnp density_matching density_gradient mab nucleic_acid virus_vlp membrane silica inorganic_np cellulose carbohydrate polymer small_molecule mwl mwl_interaction standard_control protein_other unclassified );
my @crows;
for my $c ( @order ) {
    my %s;
    for my $d ( @dbs ) {
        my $k = $d->{ c }{ classes }{ $c } or next;
        $s{ $_ } += $k->{ $_ } // 0 for qw( datasets datasets_sample_level cell_channels experiments with_model with_hpc_model with_mc_model );
    }
    push @crows, [ $label{ $c } // $c, "`$c`", map { fmt( $s{ $_ } ) } qw( datasets datasets_sample_level cell_channels experiments with_model with_mc_model ) ];
}
$out .= "## Datasets by application class\n\n";
$out .= "A dataset (a triple: one cell, channel and wavelength) can carry more than one class. 'Sample-level' means the class was found in the sample, analyte, buffer or cell text; otherwise it came from the run or project text. Multi-wavelength classes come from the data themselves.\n\n";
$out .= table( [ 'class', 'id', 'datasets', 'of which sample-level', 'cell-channels', 'experiments', 'datasets with a model', 'with a Monte Carlo model' ], @crows );

# class x top rotor speed and class x optics (datasets)
for my $spec ( [ 'datasets_by_max_speed', 'Datasets by application class and the run\'s top rotor speed (rpm, bin start)', sub { ( $a eq 'unknown' ) <=> ( $b eq 'unknown' ) || $a <=> $b } ],
               [ 'datasets_by_optics', 'Datasets by application class and optics', sub { $a cmp $b } ] ) {
    my ( $key, $title, $cmp ) = @$spec;
    my ( %x, %cols );
    for my $d ( @dbs ) {
        for my $c ( @order ) {
            my $h = as_hash( $d->{ c }{ classes }{ $c }{ $key } ) or next;
            for my $b ( keys %$h ) { $x{ $c }{ $b } += $h->{ $b }; $cols{ $b } = 1; }
        }
    }
    next unless %cols;
    my @cols = sort $cmp keys %cols;
    $out .= "$title:\n\n" . table( [ 'class', @cols ], map { my $c = $_; [ "`$c`", map { fmt( $x{ $c }{ $_ } ) } @cols ] } grep { $x{ $_ } } @order );
}

# ------------------------------------------------------------------ 3. optics, wavelengths, instruments

my %optname = ( RA => 'radial absorbance', RI => 'radial intensity', IP => 'interference', FI => 'fluorescence', WA => 'wavelength scan, absorbance', WI => 'wavelength scan, intensity', unknown => 'unknown' );
my $opt = sum_hash( \@dbs, 'datasets_by_optics' );
$out .= "## Optics\n\n" . table( [ 'data type', 'code', 'datasets' ], map { [ $optname{ $_ } // $_, "`$_`", fmt( $opt->{ $_ } ) ] } sort { $opt->{ $b } <=> $opt->{ $a } } keys %$opt );
my $wlc = sum_hash( \@dbs, 'channels_by_wavelength_count' );
$out .= "Absorbance and intensity cell-channels by number of wavelengths:\n\n" . table( [ 'wavelengths', 'cell-channels' ], map { [ $_, fmt( $wlc->{ $_ } ) ] } grep { exists $wlc->{ $_ } } qw( 1 2 3 4-9 10-49 50+ ) );
my $wl = sum_hash( \@dbs, 'datasets_by_wavelength' );
$out .= "Datasets by wavelength (nm):\n\n" . table( [ 'wavelength', 'datasets' ], map { [ $_, fmt( $wl->{ $_ } ) ] } grep { exists $wl->{ $_ } } ( '<240', '240-269', '270-289', '290-399', '400-599', '600-700', '>700', 'non-numeric', 'unknown' ) );
$out .= sprintf( "Instruments: %s, of which Optima %s. Experiments on an Optima: %s.\n\n", fmt( sum_key( \@dbs, 'instruments' ) ), fmt( sum_key( \@dbs, 'instruments_optima' ) ), fmt( sum_key( \@dbs, 'experiments_on_optima' ) ) );

# ------------------------------------------------------------------ 4. methods and fits

my $mf = sum_hash( \@dbs, 'models_by_family' );
my %fam;
for my $k ( keys %$mf ) {
    my ( $f, $src ) = split m{/}, $k, 2;
    $fam{ $f }{ $src } += $mf->{ $k };
}
my $dfam = sum_hash( \@dbs, 'datasets_by_family' );
$out .= "## Analysis methods\n\n" . table( [ 'method', 'models, HPC', 'models, desktop', 'models, other', 'datasets with a model of this method' ],
    map { [ $_, fmt( $fam{ $_ }{ hpc } ), fmt( $fam{ $_ }{ local } ), fmt( $fam{ $_ }{ other } ), fmt( $dfam->{ $_ } ) ] } sort { ( $dfam->{ $b } // 0 ) <=> ( $dfam->{ $a } // 0 ) } keys %fam );
my $flags = sum_hash( \@dbs, 'models_flags' );
$out .= sprintf( "Model records: %s. Monte Carlo: %s. Fit meniscus or bottom: %s. Iterative: %s. Global: %s. Unparsed descriptions: %s. Not linked to a dataset: %s.\n\n",
    fmt( sum_key( \@dbs, 'models' ) ), map { fmt( $flags->{ $_ } ) } qw( mc fit_meniscus_bottom iterative global unparsed no_edit_link ) );
my $hm = sum_hash( \@dbs, 'hpc_requests_by_method' );
$out .= "HPC requests by method:\n\n" . table( [ 'method', 'requests' ], map { [ $_, fmt( $hm->{ $_ } ) ] } sort { $hm->{ $b } <=> $hm->{ $a } } keys %$hm );

# RMSD quantiles of each dataset's best model, by optics, from log10 bins of 0.1
my %rm;
for my $d ( @dbs ) {
    my $h = as_hash( $d->{ c }{ best_rmsd_log10_by_optics } ) or next;
    for my $o ( keys %$h ) { my $in = as_hash( $h->{ $o } ); $rm{ $o }{ $_ } += $in->{ $_ } for keys %$in; }
}
my @rrows;
for my $o ( sort keys %rm ) {
    my @bins = sort { $a <=> $b } keys %{ $rm{ $o } };
    my $n = 0; $n += $rm{ $o }{ $_ } for @bins;
    my @q;
    for my $p ( 0.1, 0.5, 0.9 ) {
        my $cum = 0;
        for my $b ( @bins ) { $cum += $rm{ $o }{ $b }; if ( $cum >= $p * $n ) { push @q, sprintf( '%.2g', 10 ** ( $b + 0.05 ) ); last; } }
    }
    push @rrows, [ $optname{ $o } // $o, fmt( $n ), @q ];
}
$out .= "Best-fit RMSD per dataset (signal units of each optics type; bin centres of 0.1 decade):\n\n" . table( [ 'optics', 'datasets', '10th pct', 'median', '90th pct' ], @rrows );

# ------------------------------------------------------------------ 5. run conditions

my $sp = sum_hash( \@dbs, 'experiments_by_max_speed' );
$out .= "## Run conditions (experiments)\n\n" . table( [ 'top speed (rpm, bin start)', 'experiments' ], map { [ $_, fmt( $sp->{ $_ } ) ] } sort { $a <=> $b } keys %$sp );
my $du = sum_hash( \@dbs, 'experiments_by_duration' );
$out .= table( [ 'total run time', 'experiments' ], map { [ $_, fmt( $du->{ $_ } ) ] } grep { exists $du->{ $_ } } qw( <1h 1-3h 3-6h 6-12h 12-24h 24-48h 48h+ unknown ) );
my $tp = sum_hash( \@dbs, 'experiments_by_temp' );
$out .= table( [ 'temperature (deg C, nearest 5)', 'experiments' ], map { [ $_, fmt( $tp->{ $_ } ) ] } sort { ( $a eq 'unknown' ) <=> ( $b eq 'unknown' ) || $a <=> $b } keys %$tp );
my $et = sum_hash( \@dbs, 'experiments_by_type' );
$out .= table( [ 'experiment type', 'experiments' ], map { [ $_, fmt( $et->{ $_ } ) ] } sort { $et->{ $b } <=> $et->{ $a } } keys %$et );
$out .= sprintf( "Multi-speed experiments: %s. Datasets in a buffer of density >= the rules threshold: %s.\n\n", fmt( sum_key( \@dbs, 'experiments_multi_speed' ) ), fmt( sum_key( \@dbs, 'datasets_dense_buffer' ) ) );

# ------------------------------------------------------------------ 6. GMP and automation

my %af;
for my $t ( qw( autoflow_by_type autoflowHistory_by_type ) ) {
    my $h = sum_hash( \@dbs, $t );
    $af{ $_ } += $h->{ $_ } for keys %$h;
}
$out .= "## Automated (autoflow) runs\n\n" . table( [ 'type / GMP', 'runs (current + history)' ], map { [ $_, fmt( $af{ $_ } ) ] } sort keys %af ) if %af;
my $ab = sum_hash( \@dbs, 'abde_analyses_by_etype' );
$out .= "ABDE analyses by type: " . join( ', ', map { "$_ " . fmt( $ab->{ $_ } ) } sort keys %$ab ) . "\n\n" if %$ab;

# GMP reports and e-signature sets (v4; v5 adds the history table). Pending sets stay in
# autoflowGMPReportEsign; us_esigner_gmp moves a set to autoflowGMPReportEsignHistory when the
# last signer signs, so completed sets are counted from the history table. Census v4 files lack
# that key, and their completed sets are reported as not counted.
my $gr  = sum_hash( \@dbs, 'gmp_reports_by_year' );
my $ge2 = sum_hash( \@dbs, 'gmp_esign_by_year_status' );
my $gh2 = sum_hash( \@dbs, 'gmp_esign_history_by_year_status' );
my @with_live = grep { exists $_->{ c }{ gmp_esign_by_year_status } } @dbs;
my $n_hist    = grep { exists $_->{ c }{ gmp_esign_history_by_year_status } } @with_live;
my ( %pend, %done, %odd, %gyears );
for my $k ( keys %$ge2 ) { my ( $y, $s ) = split m{/}, $k, 2; $gyears{ $y } = 1; if ( $s eq 'YES' ) { $done{ $y } += $ge2->{ $k } } else { $pend{ $y } += $ge2->{ $k } } }
for my $k ( keys %$gh2 ) { my ( $y, $s ) = split m{/}, $k, 2; $gyears{ $y } = 1; if ( $s eq 'YES' ) { $done{ $y } += $gh2->{ $k } } else { $odd{ $y } += $gh2->{ $k } } }
$gyears{ $_ } = 1 for keys %$gr;
if ( %gyears ) {
    my @ys = sort { ( $a eq 'unknown' ) <=> ( $b eq 'unknown' ) || $a cmp $b } keys %gyears;
    my $counted = @with_live && $n_hist == @with_live;
    my ( $tr, $tp, $td ) = ( 0, 0, 0 );
    my @rows = map { my $y = $_; $tr += $gr->{ $y } // 0; $tp += $pend{ $y } // 0; $td += $done{ $y } // 0;
                     [ $y, fmt( $gr->{ $y } ), fmt( $pend{ $y } ), $counted ? fmt( $done{ $y } ) : 'not counted' ] } @ys;
    push @rows, [ '**all**', fmt( $tr ), fmt( $tp ), $counted ? fmt( $td ) : 'not counted' ];
    $out .= "GMP reports and e-signature sets. Report years are the year of the last change (timeCreated updates on every change); signature-set years are the year of their run ('unknown' = run not found). Pending sets are in autoflowGMPReportEsign; completed sets are moved to autoflowGMPReportEsignHistory:\n\n"
          . table( [ 'year', 'GMP reports', 'signature sets pending', 'signature sets completed' ], @rows );
    $out .= sprintf( "Completed sets are not counted for %d of the %d databases that have the e-signature table: their census (v4) did not read the history table.\n\n", @with_live - $n_hist, scalar @with_live ) unless $counted;
    my $nodd = 0; $nodd += $_ for values %odd;
    $out .= "Rows in the history table that are not complete (eSignStatusAll = NO): " . fmt( $nodd ) . ".\n\n" if $nodd;
}

# ------------------------------------------------------------------ 6b. AAV, multi-wavelength SV, ABDE

$out .= "## AAV, multi-wavelength SV and ABDE\n\n";

# Buoyancy (ABDE) experiments
my $by = sum_hash( \@dbs, 'buoyancy_experiments_by_year' );
my $nby = 0; $nby += $by->{ $_ } for keys %$by;
my $dbs_b = grep { my $h = as_hash( $_->{ c }{ buoyancy_experiments_by_year } ); $h && grep { $_ > 0 } values %$h } @dbs;
$out .= sprintf( "Buoyancy (ABDE) experiments: %s, in %d databases. People linked to them (experimentPerson; summed over databases, so a person in two databases counts twice): %s.\n\n",
    fmt( $nby ), $dbs_b, fmt( sum_key( \@dbs, 'buoyancy_people' ) ) );
$out .= table( [ 'year', 'buoyancy experiments' ], map { [ $_, fmt( $by->{ $_ } ) ] } sort keys %$by ) if %$by;

# ABDE range: users have imported ABDE runs as velocity to get past import bugs (#133, #413)
my $al = sum_hash( \@dbs, 'abde_like_velocity_experiments_by_year' );
my $nal = 0; $nal += $al->{ $_ } for keys %$al;
my $ev = sum_hash( \@dbs, 'abde_like_velocity_by_evidence' );
$out .= sprintf( "Velocity-typed experiments that look like ABDE (a gradient-forming buffer or analyte, and/or density-gradient text on a dataset): %s (%s), of which multi-speed: %s.\n\n",
    fmt( $nal ), %$ev ? join( ', ', map { "$_ " . fmt( $ev->{ $_ } ) } sort keys %$ev ) : 'none',
    fmt( sum_key( \@dbs, 'abde_like_velocity_multispeed' ) ) );
$out .= sprintf( "**ABDE experiments, range: %s (buoyancy-typed only) to %s (plus ABDE-like velocity-typed).**\n\n", fmt( $nby ), fmt( $nby + $nal ) );
if ( %$al ) {
    my %yrs = map { $_ => 1 } ( keys %$by, keys %$al );
    $out .= table( [ 'year', 'buoyancy-typed', 'ABDE-like velocity-typed', 'high estimate' ],
        map { [ $_, fmt( $by->{ $_ } ), fmt( $al->{ $_ } ), fmt( ( $by->{ $_ } // 0 ) + ( $al->{ $_ } // 0 ) ) ] } sort keys %yrs );
}

# Automated runs by type, GMP flag and year, with first and last month
my $afy = sum_hash( \@dbs, 'autoflow_by_type_year' );
my ( %afrows, %afyears );
for my $k ( keys %$afy ) {
    my ( $t, $g, $y ) = split m{/}, $k, 3;
    $afrows{ "$t/$g" }{ $y } += $afy->{ $k };
    $afyears{ $y } = 1;
}
my %fl;
for my $d ( @dbs ) {
    my $h = as_hash( $d->{ c }{ autoflow_first_last } ) or next;
    for my $k ( keys %$h ) {
        my ( $f, $l ) = ( $h->{ $k }{ first }, $h->{ $k }{ last } );
        $fl{ $k }{ first } = $f if !defined $fl{ $k }{ first } || $f lt $fl{ $k }{ first };
        $fl{ $k }{ last }  = $l if !defined $fl{ $k }{ last }  || $l gt $fl{ $k }{ last };
    }
}
if ( %afrows ) {
    my @ys = sort keys %afyears;
    $out .= "Automated (autoflow) runs, live and history together, by type and GMP flag:\n\n"
          . table( [ 'type / GMP', @ys, 'first', 'last' ], map { my $k = $_; [ $k, ( map { fmt( $afrows{ $k }{ $_ } ) } @ys ), $fl{ $k }{ first } // '-', $fl{ $k }{ last } // '-' ] } sort keys %afrows );
}
$out .= sprintf( "VEL-MWL GMP analyses: %s, of which with species selections: %s.\n\n", fmt( sum_key( \@dbs, 'velmwl_analyses' ) ), fmt( sum_key( \@dbs, 'velmwl_with_species_selection' ) ) );

# Velocity experiments by year and their largest wavelength count in one cell-channel
my $vw = sum_hash( \@dbs, 'velocity_experiments_by_year_maxwl' );
my ( %vrow );
for my $k ( keys %$vw ) { my ( $y, $b ) = split m{/}, $k, 2; $vrow{ $y }{ $b } += $vw->{ $k }; }
if ( %vrow ) {
    my @bins = qw( none 1 2 3 4-9 10-49 50+ );
    $out .= "Velocity experiments (species-fit runs excluded) by year and the largest number of wavelengths in one absorbance or intensity cell-channel ('none' = interference or fluorescence only):\n\n"
          . table( [ 'year', @bins, '3 or more', '4 or more' ], map {
                my $y = $_; my $h = $vrow{ $y };
                my $ge3 = 0; $ge3 += $h->{ $_ } // 0 for qw( 3 4-9 10-49 50+ );
                my $ge4 = $ge3 - ( $h->{ 3 } // 0 );
                [ $y, ( map { fmt( $h->{ $_ } ) } @bins ), fmt( $ge3 ), fmt( $ge4 ) ] } sort keys %vrow );
}

# AAV analytes (the rules' aav_analyte_regex), the experiments using them, and the models on those experiments
$out .= sprintf( "Analytes whose description matches the AAV pattern (rules aav_abde.aav_analyte_regex): %s, of which with an extinction profile: %s.\n\n",
    fmt( sum_key( \@dbs, 'analytes_aav_regex' ) ), fmt( sum_key( \@dbs, 'analytes_aav_regex_with_extinction' ) ) );
my $ae = sum_hash( \@dbs, 'aav_analyte_experiments_by_year_type' );
my ( %aerow, %aetypes );
for my $k ( keys %$ae ) { my ( $y, $t ) = split m{/}, $k, 2; $aerow{ $y }{ $t } += $ae->{ $k }; $aetypes{ $t } = 1; }
if ( %aerow ) {
    my @ts = sort keys %aetypes;
    $out .= "Experiments with an AAV-pattern analyte in a solution, by year and experiment type:\n\n"
          . table( [ 'year', @ts ], map { my $y = $_; [ $y, map { fmt( $aerow{ $y }{ $_ } ) } @ts ] } sort keys %aerow );
}
for my $spec ( [ 'models_on_aav_analyte_experiments', 'Models on those experiments, by method' ], [ 'models_on_ssf_experiments', 'Models on MWL species-fit runs (SSF-<runID>), by method' ] ) {
    my ( $key, $title ) = @$spec;
    my $h = sum_hash( \@dbs, $key );
    next unless %$h;
    my %f;
    for my $k ( keys %$h ) { my ( $fam, $src ) = split m{/}, $k, 2; $f{ $fam }{ $src } += $h->{ $k }; }
    $out .= "$title:\n\n" . table( [ 'method', 'HPC', 'desktop', 'other' ], map { [ $_, fmt( $f{ $_ }{ hpc } ), fmt( $f{ $_ }{ local } ), fmt( $f{ $_ }{ other } ) ] } sort keys %f );
}
$out .= sprintf( "MWL species-fit runs: %s experiments with %s datasets; %s of them come from a run with an AAV-pattern analyte. They are synthetic, so they are left out of the class table.\n\n",
    fmt( sum_key( \@dbs, 'ssf_experiments' ) ), fmt( sum_key( \@dbs, 'ssf_datasets' ) ), fmt( sum_key( \@dbs, 'ssf_of_aav_experiments' ) ) );

# Gradient-forming buffers (CsCl, Nycodenz, iodixanol, ...)
my $ge = sum_hash( \@dbs, 'gradient_experiments_by_type' );
$out .= sprintf( "Buffers with a gradient-forming component: %s. Gradient-forming analytes: %s. Experiments using them: %s.\n\n",
    fmt( sum_key( \@dbs, 'buffers_gradient' ) ), fmt( sum_key( \@dbs, 'analytes_gradient_forming' ) ),
    %$ge ? join( ', ', map { "$_ " . fmt( $ge->{ $_ } ) } sort keys %$ge ) : '0' );

# ------------------------------------------------------------------ 7. by year

my $ey = sum_hash( \@dbs, 'experiments_by_year' );
my $hy = sum_hash( \@dbs, 'hpc_requests_by_year' );
my %years = map { $_ => 1 } grep { /^\d{4}$/ && $_ >= 1990 } ( keys %$ey, keys %$hy );
$out .= "## By year\n\n" . table( [ 'year', 'experiments', 'HPC requests' ], map { [ $_, fmt( $ey->{ $_ } ), fmt( $hy->{ $_ } ) ] } sort keys %years );

# ------------------------------------------------------------------ 8. storage

my $tb = sum_hash( \@dbs, 'table_bytes_approx' );
$out .= "## Storage (approximate, InnoDB statistics)\n\n" . table( [ 'table', 'GB' ], map { [ $_, sprintf( '%.1f', $tb->{ $_ } / 1e9 ) ] } sort { $tb->{ $b } <=> $tb->{ $a } } keys %$tb );

# ------------------------------------------------------------------ 9. possible copies across databases

my @dup;
for my $i ( 0 .. $#dbs ) {
    for my $j ( $i + 1 .. $#dbs ) {
        my ( $A, $B ) = ( $dbs[ $i ], $dbs[ $j ] );
        my $same_name = defined $A->{ name_hash } && defined $B->{ name_hash } && $A->{ name_hash } eq $B->{ name_hash };
        my $jac = jaccard( $A->{ sketch }, $B->{ sketch } );
        next unless $same_name || ( defined $jac && $jac >= 0.05 );
        push @dup, [ "$A->{host}:$A->{db}", "$B->{host}:$B->{db}", $same_name ? 'yes' : 'no', defined $jac ? sprintf( '%.2f', $jac ) : '-' ];
    }
}
$out .= "## Possible copies (same name or shared rawData GUIDs)\n\n" . ( @dup ? table( [ 'database', 'database', 'same name', 'estimated GUID overlap (Jaccard)' ], @dup ) . "Re-run with --exclude host:db to drop a copy from the totals.\n\n" : "None found.\n\n" );

print $out;

sub jaccard {
    my ( $sa, $sb ) = @_;
    return undef unless @$sa && @$sb;
    my $k = @$sa < @$sb ? scalar @$sa : scalar @$sb;
    my %ina = map { $_ => 1 } @$sa;
    my %inb = map { $_ => 1 } @$sb;
    my %u = ( %ina, %inb );
    my @union = ( sort { $a <=> $b } keys %u )[ 0 .. $k - 1 ];
    my $both = grep { $ina{ $_ } && $inb{ $_ } } @union;
    return $both / $k;
}
