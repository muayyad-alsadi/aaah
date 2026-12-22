<<< @b
cmd/app/main.go
<<<<<<< SEARCH
func run(args []string) error {
...body
	return err
=======
func run(args []string) error {
...body
	return fmt.Errorf("open: %w", err)
>>>>>>> REPLACE

internal/local/util.go:80-110
<<<<<<< SEARCH
	return nil
=======
	return err
>>>>>>> REPLACE
>>> @b
