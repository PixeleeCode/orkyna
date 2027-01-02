# Lecteur de l'hôte T89, exécuté depuis / dans Orkyna-T89. Aucune commande.
use strict;
use warnings;
use Fcntl qw(:DEFAULT :mode);

my ($name) = @ARGV;
exit 1 unless @ARGV == 1 && $name =~ /\A(shipping\.py|other\.py|absent\.py)\z/;
$name = $1;

# Ancrer chaque composant avant de passer au suivant, sans suivre de lien.
for my $part (qw(home t89 atelier)) {
    sysopen(my $dir, $part, O_RDONLY | O_DIRECTORY | O_NOFOLLOW) or exit 1;
    chdir($dir) or exit 1;
}

my @before = lstat($name);
if (!@before) {
    exit 1 unless $!{ENOENT};
    print "missing\n";
    exit 0;
}
exit 1 if $name eq 'absent.py' || !S_ISREG($before[2]) || $before[3] != 1 || $before[7] > 1024;
sysopen(my $file, $name, O_RDONLY | O_NOFOLLOW | O_NONBLOCK) or exit 1;
my $identity = join(':', @before[0,1,2,3,7,9,10]);
sub same_file {
    return @_ && join(':', @_[0,1,2,3,7,9,10]) eq $identity;
}
exit 1 unless same_file(stat($file));
my $n = sysread($file, my $data, 1025);
exit 1 unless defined($n) && $n == $before[7];
exit 1 unless same_file(stat($file)) && same_file(lstat($name));
print "read\n", $data;
