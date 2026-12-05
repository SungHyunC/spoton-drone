/* Prints "name size" for every SPOT wire struct; compared with proto.py by test_proto.py. */
#include <stdio.h>

#include "../qnx/common/spoton_proto.h"

int main(void)
{
    printf("hdr %zu\n", sizeof(spot_hdr_t));
    printf("det_batch %zu\n", sizeof(spot_det_batch_t));
    printf("det %zu\n", sizeof(spot_det_t));
    printf("hb %zu\n", sizeof(spot_hb_t));
    printf("cmd %zu\n", sizeof(spot_cmd_t));
    printf("edge_batch %zu\n", sizeof(spot_edge_batch_t));
    printf("edge %zu\n", sizeof(spot_edge_t));
    printf("status %zu\n", sizeof(spot_status_t));
    return 0;
}
