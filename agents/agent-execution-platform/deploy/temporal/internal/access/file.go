package access

import (
	"errors"
	"io"
	"os"
	"path/filepath"
	"strings"

	"golang.org/x/sys/unix"
)

// Load reads two separate installation inputs. Neither the digest nor this
// permission check establishes release approval or authenticates the installer.
func Load(policyPath, pinPath string) (*Policy, error) {
	pin, err := protectedRead(pinPath, 65)
	if err != nil {
		return nil, err
	}
	data, err := protectedRead(policyPath, MaxPolicyBytes)
	if err != nil {
		return nil, err
	}
	return Parse(data, strings.TrimSuffix(string(pin), "\n"))
}

func protectedRead(path string, limit int) ([]byte, error) {
	fail := errors.New("protected_file_invalid")
	if !filepath.IsAbs(path) || filepath.Clean(path) != path {
		return nil, fail
	}
	// Resolve every component through an already opened directory. An ancestor
	// swap cannot turn the subsequent open into a symlink traversal.
	dir, err := unix.Open("/", unix.O_RDONLY|unix.O_DIRECTORY|unix.O_CLOEXEC, 0)
	if err != nil {
		return nil, fail
	}
	parts := strings.Split(strings.TrimPrefix(path, "/"), "/")
	for _, part := range parts[:len(parts)-1] {
		next, e := unix.Openat(dir, part, unix.O_RDONLY|unix.O_DIRECTORY|unix.O_NOFOLLOW|unix.O_CLOEXEC, 0)
		unix.Close(dir)
		if e != nil {
			return nil, fail
		}
		dir = next
	}
	fd, err := unix.Openat(dir, parts[len(parts)-1], unix.O_RDONLY|unix.O_NOFOLLOW|unix.O_NONBLOCK|unix.O_CLOEXEC, 0)
	unix.Close(dir)
	if err != nil {
		return nil, fail
	}
	f := os.NewFile(uintptr(fd), "protected-input")
	defer f.Close()
	st, err := f.Stat()
	if err != nil {
		return nil, fail
	}
	var sys unix.Stat_t
	if unix.Fstat(fd, &sys) != nil || !st.Mode().IsRegular() || st.Mode().Perm()&0077 != 0 || sys.Uid != uint32(os.Geteuid()) || sys.Nlink != 1 || st.Size() > int64(limit) {
		return nil, fail
	}
	data, err := io.ReadAll(io.LimitReader(f, int64(limit+1)))
	if err != nil || len(data) > limit {
		return nil, fail
	}
	return data, nil
}
