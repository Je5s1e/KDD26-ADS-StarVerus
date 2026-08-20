use vstd::prelude::*;

use super::common::MAX_PADDR;

verus! {

/// The tracked struct of the real struct.
pub tracked struct MemRegionModel {
    pub ghost base: int,           // ghost field: abstract base address
    pub ghost len: int,            // ghost field: abstract length in bytes
    pub ghost typ: int,            // ghost field: abstract type as integer (corresponds to MemoryRegionType)
    pub ghost end_addr: int,       // ghost derived field: base + len
}

} // verus!
verus! {

impl MemRegionModel {
    // A type invariant is a rule that must always be true for a type's valid objects.
    pub open spec fn inv(&self) -> bool {
        &&& self.base >= 0                                    // Base address must be non-negative
        &&& self.len >= 0                                     // Length must be non-negative
        &&& self.base + self.len <= MAX_PADDR as int         // From context: total region must fit within MAX_PADDR
        &&& self.end_addr == self.base + self.len            // Derived field relationship
        &&& self.typ >= 0 && self.typ <= 7                   // MemoryRegionType variants range from 0 to 7
    }

    // Helper function to check if this region is a sub-region of another
    pub open spec fn is_sub_region(&self, old_region: &Self) -> bool {
        self.typ == old_region.typ && old_region.base <= self.base <= self.end_addr <= old_region.end_addr
    }

    // Helper function to check if this region is separate from another
    pub open spec fn is_separate(&self, region: &Self) -> bool {
        self.end_addr <= region.base || region.end_addr <= self.base
    }

}

} // verus!