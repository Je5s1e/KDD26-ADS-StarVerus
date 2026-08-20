use vstd::prelude::*;
use core::result::Result;
use super::vmrw::{VmReader, VmWriter};
use crate::{common::*, error::Error};
use crate::io::model::VmIoModel;

verus! {

#[cfg(FALSE)]
pub fn rw_fallible<FallibilityR, FallibilityW>(
    reader: &mut VmReader<'_, FallibilityR>,
    writer: &mut VmWriter<'_, FallibilityW>,
) -> (res: Result<usize, (Error, usize)>)
{
    let copy_len = if reader.remain() < writer.avail() {
        reader.remain()
    } else {
        writer.avail()
    };
    if copy_len == 0 {
        return Ok(0);
    }
    // SAFETY: The source and destination are subsets of memory ranges specified by
    // the reader and writer, so they are either valid for reading and writing or in
    // user space.

    let copied_len = unsafe {
        let copied_len = memcpy_fallible(writer.cursor, reader.cursor, copy_len);
        reader.cursor = pnt_add(reader.cursor, copied_len);
        writer.cursor = mut_pnt_add(writer.cursor, copied_len);
        copied_len
    };
    if copied_len < copy_len {
        Err((Error::PageFault, copied_len))
    } else {
        Ok(copied_len)
    }
}

} // verus!
